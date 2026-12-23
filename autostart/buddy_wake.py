"""Local DST wake listener. Run with pythonw, or use --stop-helper to stop only this listener."""
from __future__ import annotations

import ctypes as C
from ctypes import wintypes as W
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time


HERE = Path(__file__).resolve().parent
ADDRESS = ("127.0.0.1", 18766)
HEALTH = b"DST-Buddy-Wake/1"
CLIENTS = {"dontstarve_steam_x64.exe": "bin64", "dontstarve_steam.exe": "bin"}
KEY = re.compile(rb"[0-9a-fA-F]{64}")


class ProcessInfo(C.Structure):
    _fields_ = [("session", W.DWORD), ("pid", W.DWORD), ("name", W.LPWSTR), ("sid", C.c_void_p)]


class Windows:
    """Read only process identity, session, image path and creation time."""
    def __init__(self, folder):
        k = C.WinDLL("kernel32", use_last_error=True)
        wts = C.WinDLL("wtsapi32", use_last_error=True)
        adv = C.WinDLL("advapi32", use_last_error=True)
        ptr, handle, dword = C.c_void_p, W.HANDLE, W.DWORD

        def api(lib, name, result, *args):
            func = getattr(lib, name)
            func.restype, func.argtypes = result, args
            return func

        self.enumerate = api(wts, "WTSEnumerateProcessesW", W.BOOL, handle, dword, dword, ptr, ptr)
        self.session = api(wts, "WTSQuerySessionInformationW", W.BOOL, handle, dword, C.c_int, ptr, ptr)
        self.free = api(wts, "WTSFreeMemory", None, ptr)
        self.same_user = api(adv, "EqualSid", W.BOOL, ptr, ptr)
        self.open = api(k, "OpenProcess", handle, dword, W.BOOL, dword)
        self.image = api(k, "QueryFullProcessImageNameW", W.BOOL, handle, dword, W.LPWSTR, ptr)
        self.times = api(k, "GetProcessTimes", W.BOOL, handle, ptr, ptr, ptr, ptr)
        self.close = api(k, "CloseHandle", W.BOOL, handle)
        self.wait = api(k, "WaitForSingleObject", dword, handle, dword)
        self.event = api(k, "CreateEventW", handle, ptr, W.BOOL, W.BOOL, W.LPCWSTR)
        self.open_event = api(k, "OpenEventW", handle, dword, W.BOOL, W.LPCWSTR)
        self.signal = api(k, "SetEvent", W.BOOL, handle)
        # Session-local, user-install-specific events. No HTTP shutdown endpoint.
        suffix = hashlib.sha256(os.fsencode(os.path.normcase(folder))).hexdigest()[:24]
        self.prefix = "Local\\DSTBuddyWake-" + suffix

    def stop(self):
        name = self.prefix + "-stop"
        event = self.open_event(2, False, name)  # EVENT_MODIFY_STATE
        if not event:
            return 0 if C.get_last_error() == 2 else 1
        try:
            if not self.signal(event):
                return 1
        finally:
            self.close(event)
        # Ensure the listener has actually released its port before reinstall.
        for _ in range(100):
            time.sleep(.05)
            event = self.open_event(2, False, name)
            if not event:
                return 0 if C.get_last_error() == 2 else 1
            self.close(event)
        return 1

    def active(self, number):
        state, size = C.POINTER(C.c_int)(), W.DWORD()
        if not number or not self.session(None, number, 8, C.byref(state), C.byref(size)):
            return False
        try:
            return size.value >= C.sizeof(C.c_int) and state[0] == 0  # WTSActive
        finally:
            self.free(state)

    def game(self, root):
        if not root.is_absolute():
            return None
        count, rows = W.DWORD(), C.POINTER(ProcessInfo)()
        snapshot = time.time_ns()
        if not self.enumerate(None, 0, 1, C.byref(rows), C.byref(count)):
            return None
        try:
            me = next((p for p in rows[:count.value] if p.pid == os.getpid()), None)
            if not me or not me.sid or not self.active(me.session):
                return None
            found = []
            for p in rows[:count.value]:
                name = (p.name or "").lower()
                if (p.session != me.session or name not in CLIENTS or not p.sid
                        or not self.same_user(me.sid, p.sid)):
                    continue
                created = self.verify(p.pid, root / CLIENTS[name] / name)
                if created and created <= snapshot:  # reject PIDs recycled after enumeration
                    found.append((p.pid, created))
            return found[0] if len(found) == 1 else None
        finally:
            self.free(rows)

    def verify(self, pid, expected):
        proc = self.open(0x101000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        if not proc:
            return None
        try:
            path = C.create_unicode_buffer(32768)
            n = W.DWORD(len(path))
            stamps = [C.c_ulonglong() for _ in range(4)]
            if (self.image(proc, 0, path, C.byref(n)) and Path(path.value) == expected
                    and self.times(proc, *(C.byref(t) for t in stamps)) and self.wait(proc, 0) == 258):
                return (stamps[0].value - 116444736000000000) * 100
        finally:
            self.close(proc)

    def launch(self, base, game):
        # The child retains the event handle even if an installer restarts
        # pythonw before the controller has finished importing its dependencies.
        lock = self.event(None, True, False, self.prefix + "-controller")
        if not lock:
            raise C.WinError(C.get_last_error())
        try:
            if C.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
                return None
            exe, script = base / "venv/Scripts/python.exe", base / "xiaobai.py"
            if not exe.is_file() or not script.is_file():
                raise FileNotFoundError()
            info = subprocess.STARTUPINFO()
            os.set_handle_inheritable(lock, True)
            info.lpAttributeList = {"handle_list": [lock]}
            return subprocess.Popen([str(exe), str(script), "--game-session", str(game[0])],
                                    cwd=base, env=dict(os.environ, PYTHONUTF8="1"),
                                    creationflags=subprocess.CREATE_NO_WINDOW,
                                    startupinfo=info, close_fds=True, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        finally:
            self.close(lock)


def listening(port):
    with socket.socket() as sock:
        sock.settimeout(.25)
        return sock.connect_ex(("127.0.0.1", port)) == 0


class Wake:
    """Serialized HTTP callbacks. No game polling or unsolicited restarts."""
    def __init__(self, folder, win):
        self.folder, self.win = folder, win
        self.child = self.game = None
        self.stopped = False
        self.retry = self.failures = 0

    def request(self):
        base = self.folder.parent
        flag = base / "end-session.flag"
        root = Path((self.folder / "game.txt").read_text(encoding="utf-8-sig").strip())
        game = self.win.game(root)
        if not game:
            return 409
        if game != self.game:
            self.game, self.stopped = game, False
            self.retry = self.failures = 0
            # Preserve a stop from this game, including across helper restarts.
            if flag.exists() and flag.stat().st_mtime_ns < game[1]:
                flag.unlink(missing_ok=True)
        if self.stopped or flag.exists():
            self.stopped = True
            return 409
        now = time.monotonic()
        if self.child is not None and self.child.poll() is None:
            return 204
        if now < self.retry:
            return 503
        config = base / "team_config.json"
        cfg = json.loads(config.read_text(encoding="utf-8-sig")) if config.is_file() else {}
        port = int(cfg.get("port") or 8766)
        if not 1 <= port <= 65535 or port == ADDRESS[1]:
            return 503
        if listening(port):
            self.failures = 0
            return 204
        self.retry = now + min(120, 3 * 2 ** min(self.failures, 6))
        self.failures += 1
        if flag.exists() or self.win.game(root) != game:
            return 409
        self.child = self.win.launch(base, game)
        return 204


class Handler(BaseHTTPRequestHandler):
    timeout = 2

    def log_message(self, *args):
        pass  # No URLs, keys, request bodies or tracebacks.

    def send_error(self, code, *args, **kwargs):
        self.reply(code)

    def reply(self, status, data=b""):
        self.close_connection = True
        self.send_response_only(status)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Type", "text/plain")
        self.send_header("Connection", "close")
        self.end_headers()
        if data:
            self.wfile.write(data)

    def parse_request(self):
        if not super().parse_request():
            return False
        if "Origin" in self.headers or "Sec-Fetch-Site" in self.headers:
            self.reply(403)
            return False
        return True

    def do_GET(self):
        if self.path == "/health":
            self.reply(200, HEALTH)
        else:
            self.reply(404)

    def do_POST(self):
        if self.path != "/v1/wake":
            return self.reply(404)
        if "Transfer-Encoding" in self.headers or self.headers.get_all("Content-Length") != ["64"]:
            return self.reply(400)
        try:
            key = (self.server.wake.folder / "wake.key").read_bytes().strip()
        except OSError:
            return self.reply(503)
        body = self.rfile.read(64)
        if not KEY.fullmatch(key) or not hmac.compare_digest(body, key):
            return self.reply(403)
        try:
            status = self.server.wake.request()
        except (OSError, TypeError, ValueError, AttributeError, OverflowError):
            status = 503
        self.reply(status)


class Server(HTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, *args):
        pass


def main():
    if os.name != "nt" or sys.argv[1:] not in ([], ["--stop-helper"]):
        return 2
    win = Windows(HERE)
    if sys.argv[1:]:
        return win.stop()
    event = win.event(None, True, False, win.prefix + "-stop")
    if not event:
        return 1
    try:
        if C.get_last_error() == 183:
            return 0
        with Server(ADDRESS, Handler) as server:
            server.wake = Wake(HERE, win)
            server.timeout = .5
            while win.wait(event, 0) == 258:
                server.handle_request()
        return 0
    finally:
        win.close(event)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except OSError:
        sys.exit(1)
