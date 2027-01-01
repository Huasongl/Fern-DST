"""Event-driven voice presenter. A single worker owns the room and the playback queue."""
import argparse
import asyncio
from collections import deque
import logging
import os
from pathlib import Path
from types import SimpleNamespace

from team_capabilities.broadcast.host_agent import generate, PRIVATE, safe_line
from team_capabilities.broadcast.presenter import Inbox
from team_capabilities.broadcast.receiver import RoomEvents, settings
from team_capabilities.broadcast.server import open_client
from team_capabilities.broadcast.speaker import speak_reply
from team_capabilities.broadcast.state import read_state, speaker_for
from team_capabilities.paths import PROJECT_ROOT
from team_capabilities.voice.playback_gate import PlaybackGate


CHAT = "chat-only"


def scene():
    generation, game = read_state()
    if not generation or not game:
        return CHAT, {"presenter": "小克", "chat_only": True}
    return generation, game


def voice(generation):
    if generation == CHAT:
        return "buddy2", "wickerbottom"
    return speaker_for(generation)


class Presenter(Inbox):
    def __init__(self, room, *, source=scene, respond=generate, speak=False,
                 speaker=voice, cloud=None, report=print):
        super().__init__(room)
        self.source = source
        self.respond = respond
        self.speak = speak
        self.speaker = speaker
        self.cloud = cloud
        self.report = report
        self.wake = asyncio.Event()
        self.closed = asyncio.Event()
        self.recent = deque(maxlen=6)

    def sync(self):
        before = self.context
        game = super().sync()
        if before != self.context:
            self.recent.clear()
        return game

    def accept(self, room, text):
        if self.closed.is_set() or not isinstance(text, str) or PRIVATE.search(text):
            return
        before = self.seq
        super().accept(room, text)
        if self.seq != before:
            self.wake.set()

    def on_end(self):
        self.closed.set()
        self.wake.set()
        self.recent.clear()
        self.pending = None
        self.messages.clear()

    async def answer(self, event):
        generation = self.context
        epoch = self.stream_epoch
        number = event["number"]
        if event.get("game", {}).get("ghost") or not self.speaker(generation):
            return "unavailable"
        reply = safe_line(await self.respond(event, tuple(self.recent)))
        self.sync()
        if (not reply or self.closed.is_set() or generation != self.context
                or epoch != self.stream_epoch or not self.pending
                or self.pending[1] != number or self.clock() - self.pending[0] > 45):
            return "skipped"
        if self.speak:
            result = await speak_reply(self, number, reply, speaker=self.speaker, cloud=self.cloud)
            if not result["spoken"]:
                return "not spoken"
        elif not self.preview(number, reply).get("accepted"):
            return "skipped"
        if not self.closed.is_set() and self.context == generation:
            self.recent.append(reply)
        return "spoken" if self.speak else "preview"

    async def run(self):
        while not self.closed.is_set():
            self.wake.clear()
            event = self.take()
            if event:
                try:
                    result = await self.answer(event)
                except Exception as exc:
                    result = "unavailable " + type(exc).__name__
                finally:
                    self.pending = None
                self.report(result)
                continue
            if self.messages:
                delay = max(.01, self.last + 30 - self.clock())
                try:
                    await asyncio.wait_for(self.wake.wait(), delay)
                except asyncio.TimeoutError:
                    pass
            else:
                await self.wake.wait()


async def rehearse(speak=False, *, chat=False):
    def sample():
        if chat:
            return CHAT, {"presenter": "小克", "chat_only": True}
        return "demo", {"presenter": "小克", "carried": {"seeds": 6}}
    logs = []
    host = Presenter("test", source=sample, speak=speak, speaker=lambda _: voice(CHAT),
                     report=logs.append)
    events = RoomEvents(host)
    msg = SimpleNamespace(room_id="test", msg="1" if chat else "小克，攒到几粒种子啦？", msg_id="test")
    worker = asyncio.create_task(host.run())
    try:
        events.accept(msg)
        events.accept(msg)
        async with asyncio.timeout(48):
            while not logs:
                await asyncio.sleep(.05)
        print(logs[0], host.recent[-1] if host.recent else "", flush=True)
        if len(host.recent) != 1 or host.seq != 1:
            raise RuntimeError("Rehearsal did not produce one reply")
    finally:
        events.end()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


async def serve(config, speak, archive):
    # One connection per room across processes. No microphone or streaming control.
    lock = PlaybackGate(PROJECT_ROOT / "logs" / ("host-" + config["BILI_ROOM_ID"] + ".lock"))
    if not lock.acquire():
        raise RuntimeError("Presenter already active")
    try:
        host = Presenter(config["BILI_ROOM_ID"], speak=speak,
                         report=lambda status: print(status, flush=True))
        client = open_client(host, config, archive)
        tasks = []
        try:
            # The pinned Open Live transport initializes again on reconnect.
            init_room = client.init_room

            async def checked_init():
                ok = await init_room()
                if not ok or str(client.room_id) != host.room:
                    host.on_end()
                    return False
                print("room matched", flush=True)
                return True

            client.init_room = checked_init
            client.start()
            tasks = [asyncio.create_task(wait) for wait in
                     (host.run(), host.closed.wait(), client.join())]
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            host.on_end()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await asyncio.wait_for(client.stop_and_close() if client.is_running else client.close(), 10)
    finally:
        lock.release()


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--rehearse", action="store_true")
    mode.add_argument("--open-live", action="store_true")
    parser.add_argument("--chat-only-sample", action="store_true")
    parser.add_argument("--speak", action="store_true")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--archive-dir", type=Path)
    args = parser.parse_args()
    if args.speak and os.environ.get("TEAM_CAPABILITIES_TEXT_ONLY") == "1":
        parser.error("Text-only mode is active")
    if args.open_live and args.chat_only_sample:
        parser.error("Samples are for rehearsal only")
    logging.disable(logging.CRITICAL)
    try:
        if args.rehearse:
            asyncio.run(rehearse(args.speak, chat=args.chat_only_sample))
        else:
            config, missing = settings(args.config)
            if missing:
                parser.error("Missing settings: " + ", ".join(missing))
            asyncio.run(serve(config, args.speak, args.archive_dir))
    except KeyboardInterrupt:
        return
    except Exception as exc:
        parser.exit(1, "Presenter unavailable: " + type(exc).__name__ + "\n")


if __name__ == "__main__":
    main()
