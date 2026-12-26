"""Beijing Qwen 3.8 Omni Flash Realtime estimates. Never store speech or credentials."""
import logging
import threading
import time

log = logging.getLogger("buddy.game_voice")


def usage_cost(usage):
    if not isinstance(usage, dict):
        return None
    values = []
    for kind in ("input", "output"):
        detail = usage.get(kind + "_tokens_details")
        if not isinstance(detail, dict):
            return None
        pair = (detail.get("text_tokens", 0), detail.get("audio_tokens", 0))
        if any(type(n) is not int or n < 0 for n in pair) or sum(pair) != usage.get(kind + "_tokens"):
            return None
        values.extend(pair)
    # Per million tokens. Return nano-yuan to sum many short lines exactly.
    return sum(n * rate for n, rate in zip(values, (1500, 6000, 4500, 12000)))


class SpeechMeter:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.start = None
        self.total = self.count = self.unknown = 0
        self.world = None

    def tick(self, world):
        if not world:
            return
        with self.lock:
            now = self.clock()
            if self.world != world:
                self.start = now
                self.world = world
                self.total = self.count = self.unknown = 0
                log.info("meter started")
            if now - self.start >= 3600:
                log.info("hourly speech requests=%d missing_usage=%d estimate_cny=%.7f",
                         self.count, self.unknown, self.total / 1e9)
                self.start += int((now - self.start) // 3600) * 3600
                self.total = self.count = self.unknown = 0

    def record(self, slot, world, usage):
        cost = usage_cost(usage)
        with self.lock:
            if self.world != world:
                return
            self.count += 1
            if cost is None:
                self.unknown += 1
            else:
                self.total += cost
            log.info("usage slot=%s nano_cny=%s hour_count=%d hour_cny=%.7f missing_usage=%d",
                     slot, cost, self.count, self.total / 1e9, self.unknown)
