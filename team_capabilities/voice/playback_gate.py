"""Coordinate playback between the optional presenter and the game process."""
import os
from pathlib import Path
import threading

from team_capabilities.paths import PROJECT_ROOT


class PlaybackGate:
    def __init__(self, path=None):
        self.path = Path(path) if path else PROJECT_ROOT / "logs" / "voice-playback.lock"
        self.local = threading.Lock()
        self.handle = None

    def acquire(self, blocking=False):
        if blocking:
            raise ValueError("Playback only supports nonblocking attempts")
        if not self.local.acquire(False):
            return False
        try:
            self.path.parent.mkdir(exist_ok=True, parents=True)
            self.handle = self.path.open("a+b")
            self.handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self.release()
            return False

    def release(self):
        try:
            if self.handle is not None:
                self.handle.close()
                self.handle = None
        finally:
            self.local.release()

class GameActivity:
    """One delete-on-close marker per game speaker. No speech or account data."""
    def __init__(self, path=None):
        self.path = PlaybackGate(path).path
        self.marker = None

    def update(self, busy):
        if busy and self.marker is None:
            from tempfile import NamedTemporaryFile
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.marker = NamedTemporaryFile(dir=self.path.parent,
                prefix=self.path.name+".game-", suffix=".busy")
        elif not busy and self.marker is not None:
            self.marker.close()
            self.marker = None


class PresenterGate(PlaybackGate):
    """Game audio has priority even before synthesis produces its first sample."""
    def game_busy(self):
        return any(self.path.parent.glob(self.path.name+".game-*.busy"))

    def acquire(self, blocking=False):
        if self.game_busy() or not super().acquire(blocking):
            return False
        if self.game_busy():
            self.release()
            return False
        return True
