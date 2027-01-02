"""A single, isolated, offline DST Master with one native player and console RPC."""
from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
FERN = ROOT / "Fern-DST"
if str(FERN / "python") not in sys.path:
    sys.path.insert(0, str(FERN / "python"))
from tools.headless_sandbox import HeadlessDSTSandbox, CompanionTeamBridge

NAMES = {"wathgrithr": "小妮", "wickerbottom": "老奶奶", "wendy": "肥鱼"}


def _trio_reply_lines(code: str):
    """Keep a large three-player board from filling the Windows console pipe."""
    if not code.startswith("HEADLESS.http_reply(") or len(code.encode("utf8")) <= 3000:
        yield code
        return
    match = re.fullmatch(r"HEADLESS\.http_reply\((\d+), (.*)\)", code)
    if not match:
        yield code
        return
    # The console argument is a quoted JSON string. Split the inner text, never
    # the encoded Lua literal or a multibyte character.
    raw = json.loads(match[2])
    index = 1
    start = 0
    while start < len(raw):
        end = min(len(raw), start + 2800)
        while True:
            literal = json.dumps(raw[start:end], ensure_ascii=False)
            if len(literal.encode("utf8")) <= 2900:
                break
            end = start + (end - start) // 2
        final = "true" if end == len(raw) else "false"
        yield f"LAB.reply_part({match[1]},{index},{final},{literal})"
        start = end
        index += 1


def _steam_master() -> Path:
    base = Path.home() / "Documents/Klei/DoNotStarveTogether"
    log = (base / "master_server_log.txt").read_text(encoding="utf8", errors="replace")[:16384]
    found = re.search(r"DoNotStarveTogether/([0-9]+/Cluster_[0-9]+)/Master/", log)
    if not found:
        raise RuntimeError("Cannot identify the Steam Master template")
    return base / found.group(1) / "Master"


class LabEngine(HeadlessDSTSandbox):
    def __init__(self, lane: int, character: str, *, run_dir: Path, time_scale: float = 1.0):
        if lane not in (1, 2, 3) or character not in NAMES or not 0 < time_scale <= 10:
            raise ValueError("Invalid lane, character or time scale")
        self.lane = lane
        self.character = character
        self.run_dir = Path(run_dir).resolve()
        self.paused = False
        super().__init__(storage_root=self.run_dir / "live", time_scale=time_scale,
                         server_port=11010+lane, auth_port=8900+lane, master_port=27100+lane)
        self.runtime = self.run_dir / "runtime"
        self.ugc = self.run_dir / "workshop"
        self.config = self.run_dir / "template"
        self.lock = None

    duo = False
    trio = False

    def send_lua(self, code: str) -> None:
        if not self.trio:
            return super().send_lua(code)
        for line in _trio_reply_lines(code):
            super().send_lua(line)

    def _acquire(self):
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.lock = (self.run_dir / "engine.lock").open("a+b")
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(self.lock.fileno(), msvcrt.LK_NBLCK, 1)
        for port in (self.server_port, self.auth_port, self.master_port):
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.bind(("0.0.0.0", port))

    def _prepare_cluster(self):
        if not (self.config / "role.txt").exists():
            src = _steam_master()
            level = (src / "leveldataoverride.lua").read_text(encoding="utf8")
            mods = (src / "modoverrides.lua").read_text(encoding="utf8")
            # The bridge imports this mod directly with automatic team spawning disabled.
            mods, n = re.subn(r"(?s)(\bteam_capabilities\s*=\s*\{.*?\benabled\s*=\s*)true",
                               r"\g<1>false", mods)
            if n != 1:
                raise RuntimeError("Unexpected modoverrides, refusing duplicate team controller")
            steam = self.game_dir.parents[1] / "workshop"
            self.runtime.mkdir(exist_ok=True)
            data = self.runtime / "data"
            if not data.exists():
                subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                                "New-Item -ItemType Junction -Path $env:LAB_DATA -Target $env:STEAM_DATA -ErrorAction Stop | Out-Null"],
                               env={**os.environ, "LAB_DATA":str(data), "STEAM_DATA":str(self.game_dir / "data")},
                               check=True,creationflags=subprocess.CREATE_NO_WINDOW)
            if data.resolve() != (self.game_dir / "data").resolve():
                raise RuntimeError("Invalid runtime data")
            shutil.copytree(self.binary.parent, self.runtime / "bin64", dirs_exist_ok=True)
            for mod in re.findall(r"workshop-(\d+)", mods):
                folder = Path("content/322330") / mod
                source = steam / folder
                if not (source / "modinfo.lua").exists():
                    source = self.game_dir / "mods" / ("workshop-" + mod)
                shutil.copytree(source, self.runtime / "mods" / ("workshop-" + mod), dirs_exist_ok=True)
            self.config.mkdir(exist_ok=True)
            (self.config / "leveldataoverride.lua").write_text(level, encoding="utf8")
            (self.config / "modoverrides.lua").write_text(mods, encoding="utf8")
            (self.config / "role.txt").write_text(self.character, encoding="ascii")
        if (self.config / "role.txt").read_text(encoding="ascii") != self.character:
            raise RuntimeError("Mismatched engine directory")
        self.master_dir.mkdir(parents=True, exist_ok=True)
        for name in ("leveldataoverride.lua", "modoverrides.lua"):
            shutil.copy2(self.config / name, self.master_dir / name)
        (self.cluster_dir / "cluster.ini").write_text(
            "[GAMEPLAY]\ngame_mode = survival\nmax_players = 1\npvp = false\npause_when_empty = false\n"
            f"[NETWORK]\ncluster_name = OfflineLab{self.lane}\ncluster_password = {secrets.token_hex(12)}\n"
            "offline_cluster = true\nlan_only_cluster = true\ntick_rate = 30\n"
            "[MISC]\nconsole_enabled = true\n[SHARD]\nshard_enabled = false\n", encoding="ascii")
        (self.master_dir / "server.ini").write_text(
            f"[NETWORK]\nserver_port = {self.server_port}\n[SHARD]\nis_master = true\n"
            f"[STEAM]\nauthentication_port = {self.auth_port}\nmaster_server_port = {self.master_port}\n"
            "[ACCOUNT]\nencode_user_path = true\n", encoding="ascii")
        if self.log_file.exists():
            self.log_file.replace(self.run_dir / "previous.log")

    def start(self, *, boot_timeout=180):
        if self.proc and self.proc.poll() is None:
            raise RuntimeError("Already running")
        try:
            self._acquire()
            self._prepare_cluster()
            return self._boot(boot_timeout)
        except BaseException:
            self.stop()
            raise

    def _boot(self, timeout):
        self._stop_tail.clear()
        self._session_ready.clear()
        self._lua_errors.clear()
        self._events = queue.Queue()
        self.paused = False
        self.bridge = CompanionTeamBridge(self.token)
        binary = self.runtime / "bin64" / self.binary.name
        cmd = [str(binary), "-persistent_storage_root", str(self.storage_root),
               "-conf_dir", "DoNotStarveTogether", "-cluster", self.cluster_dir.name,
               "-shard", "Master", "-offline", "-console", "-ugc_directory", str(self.ugc),
               "-monitor_parent_process", str(os.getpid())]
        self.proc = subprocess.Popen(cmd, cwd=binary.parent, stdin=subprocess.PIPE,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     text=True, encoding="utf-8",
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._tail_thread = threading.Thread(target=self._tail_log, daemon=True)
        self._tail_thread.start()
        end = time.monotonic() + timeout
        offset = 0
        while not self._session_ready.wait(0.2):
            if self.log_file.exists():
                with self.log_file.open("rb") as log:
                    log.seek(offset)
                    block = log.read()
                    offset = max(0, log.tell() - 128)
                if b"SOCKET_PORT_ALREADY_IN_USE" in block or b"Invalid port selection" in block:
                    raise RuntimeError(f"DST LAN port {self.server_port} unavailable")
            if self.proc.poll() is not None or time.monotonic() > end or self._lua_errors:
                raise RuntimeError(f"DST boot failed. Check {self.log_file}")
        script = Path(__file__).with_name("engine.lua").as_posix()
        mods = (FERN / "mods/team_capabilities/scripts").as_posix()
        bound = self.run_dir / "bound-world.txt"
        expected = bound.read_text(encoding="ascii") if bound.exists() else ""
        mode = "true" if self.duo else "false"
        if self.trio:
            if not self.duo or self.character != "wickerbottom":
                raise ValueError("Trio requires the farm host")
            mode = '"trio"'
        # Startup mods can reserialize the offline user before LAB.start and
        # drop companion data. Load the exact file committed at checkpoint.
        pinned = getattr(self,"checkpoint_user",None)
        player_file = json.dumps(pinned) if pinned and self.duo else "nil"
        self.send_lua(f'dofile("{script}"); LAB.start("{mods}","{self.character}","{self.token}",{json.dumps(expected)},{mode},{player_file})')
        ready = self.wait_event("READY", timeout=15)
        bound.write_text(ready["world_id"], encoding="ascii")
        if self.duo:
            self.send_lua("LAB.pair()")
            slots = ("buddy2", "buddy1", "buddy4") if self.trio else ("buddy2", "buddy1")
            for slot in slots:
                self.wait_observed(lambda o: o.get("bound") and o.get("token"), member_id=slot, timeout=20)
            if self.trio:
                self.send_lua('LAB.command("auto 三人自主生存过冬，先保各自口粮照明、储肉、建锅和石火坑，育种照料农田，二十夜盘点")')
            else:
                self.send_lua('LAB.command("auto 双田协作，独立开荒，共享建家，育种并自然巨大化")')
            end = time.monotonic() + 20
            while time.monotonic() < end:
                states = [self.bridge.member_call("observe", slot)["state"] for slot in slots]
                if all(s.get("ready") and s.get("control",{}).get("enabled")
                       and s["control"].get("mode")=="autonomous" for s in states):
                    info = self.status()
                    if not info["invincible"]:
                        break
                time.sleep(.15)
            else:
                raise RuntimeError("Duo control or spawn protection not ready")
            self.pause()
            return info
        self.send_lua(f'LAB.command("summon {NAMES[self.character]} {self.character}")')
        self.wait_observed(lambda o: o.get("bound") and o.get("token"), timeout=15)
        self.send_lua('LAB.command("auto 独立生存")')
        end = time.monotonic() + 12
        while time.monotonic() < end:
            state = self.bridge.member_call("observe", "buddy1")["state"]
            ctrl = state.get("control") or {}
            if state.get("ready") and ctrl.get("enabled") and ctrl.get("mode") == "autonomous":
                info = self.status()
                if not info["invincible"]:
                    self.resume()
                    return info
            time.sleep(.1)
        raise RuntimeError("Autonomy not enabled")

    def status(self):
        self.send_lua("LAB.status()")
        status = self.wait_event("STATUS", timeout=5)
        expected = (1, 2, 3) if self.trio else (1, 2) if self.duo else (1,)
        if status["players"] not in expected or status["character"] != self.character:
            raise RuntimeError("Single-player invariant failed")
        return status

    def _scale(self, scale):
        self.send_lua(f"LAB.scale({scale})")
        self.wait_event("SCALE", timeout=5)
        self.paused = scale == 0

    def pause(self):
        self._scale(0)

    def resume(self):
        self._scale(self.time_scale)

    def save(self):
        """Wait for Klei to commit both the user snapshot and the world."""
        self.send_lua("LAB.save()")
        done = self.wait_event("SAVED", timeout=30)
        file = done.get("file", "")
        if not re.fullmatch(r"session/[A-Za-z0-9]+/[A-Za-z0-9]+/[0-9]+", file):
            raise RuntimeError("No matching player snapshot")
        actor = self.master_dir / "save" / file
        world = actor.parent.parent / actor.name
        if not actor.is_file() or not world.is_file():
            raise RuntimeError("Missing player or world snapshot")
        return self.status()

    def _checkpoint_dir(self, day):
        if not isinstance(day, int) or day < 1:
            raise ValueError("Expected a positive day")
        return self.run_dir / "checkpoints" / str(day)

    def checkpoint(self, day: int) -> Path:
        """Keep the first dawn snapshot. Copy only after the save callback under pause."""
        dest = self._checkpoint_dir(day)
        if (dest / "status.json").is_file():
            return dest
        running = not self.paused
        if running:
            self.pause()
        try:
            info = self.status()
            if info["day"] != day or info["dead"] or info["phase"] != "day" or info["time"] > .1:
                raise ValueError("A checkpoint needs a live actor at dawn of the requested day")
            info = self.save()
            stage = dest.with_name(f".{day}-{secrets.token_hex(4)}")
            shutil.copytree(self.master_dir / "save", stage / "save")
            (stage / "status.json").write_text(json.dumps(info), encoding="utf8")
            stage.rename(dest)
            return dest
        finally:
            if running:
                self.resume()

    def _archive_future_checkpoints(self, day: int) -> list[Path]:
        """Archive any saved checkpoints for days strictly after `day`."""
        root = self.run_dir / "checkpoints"
        if not root.is_dir():
            return []
        archived: list[Path] = []
        stamp = time.time_ns()
        for entry in sorted(root.iterdir(), key=lambda p: p.name):
            if entry.is_dir() and entry.name.isdecimal() and int(entry.name) > day:
                target = root / f"_stale_day{entry.name}_{stamp}"
                entry.rename(target)
                archived.append(target)
        return archived

    def restore(self, day: int):
        """Restart from dawn with a fresh bridge, retaining the failed timeline separately."""
        dest = self._checkpoint_dir(day)
        info = json.loads((dest / "status.json").read_text(encoding="utf8"))
        if info["character"] != self.character or info["day"] != day or info.get("phase") != "day":
            raise RuntimeError("Mismatched checkpoint")
        self.stop()
        try:
            self._acquire()
            self._prepare_cluster()
            save = self.master_dir / "save"
            archive = self.run_dir / "attempts" / f"{day}-{time.time_ns()}"
            archive.mkdir(parents=True)
            shutil.copytree(dest / "save", archive / "restore")
            if save.exists():
                save.rename(archive / "save")
            (archive / "restore").rename(save)
            if self.duo:
                users = sorted((save/"session"/info["world_id"]).glob("*/[0-9]*"),
                               key=lambda p:p.name,reverse=True)
                self.checkpoint_user = next(p.relative_to(save).as_posix() for p in users
                                            if p.name.isdecimal() and b"lab_partner" in p.read_bytes())
            result = self._boot(180)
            if result["day"] != day or result["world_id"] != info["world_id"]:
                raise RuntimeError("World checkpoint failed to restore")
            self._archive_future_checkpoints(day)
            return result
        except BaseException:
            self.stop()
            raise

    def stop(self):
        try:
            super().stop()
            if self.proc:
                self.proc.wait(timeout=5)
                self.proc.stdin.close()
        finally:
            if self.lock:
                self.lock.close()
                self.lock = None
