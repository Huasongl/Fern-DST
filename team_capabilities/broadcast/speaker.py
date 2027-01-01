"""Speak a single validated presenter reply without forwarding audience text."""
import asyncio
import os
import time

from team_capabilities.voice.playback_gate import PresenterGate
from team_capabilities.broadcast.state import read_state, speaker_for


async def speak_reply(inbox, number, text, *, cloud=None, speaker=speaker_for, gate=None):
    if os.environ.get("TEAM_CAPABILITIES_TEXT_ONLY")=="1":
        return {"spoken":False}
    result=inbox.preview(number,text)
    if not result.get("accepted") or not inbox.context:
        return {"spoken":False}
    generation=inbox.context
    epoch=inbox.stream_epoch
    identity=speaker(generation)
    if not identity:
        return {"spoken":False}
    slot,character=identity
    gate=gate or PresenterGate()
    start=time.monotonic()
    def valid():
        if epoch!=inbox.stream_epoch or generation!=inbox.context or time.monotonic()-start>15:
            return False
        current,game=inbox.source() if inbox.source else read_state()
        return current==generation and bool(game) and not game.get("ghost")
    try:
        if cloud is None:
            from team_capabilities.voice import fish_cloud as cloud
        while gate.game_busy():
            if not valid():
                return {"spoken":False}
            await asyncio.sleep(.1)
        if valid():
            ok=await cloud.play(result["draft"],cloud.selected(slot),valid=valid,
                                max_wait=max(0,15-(time.monotonic()-start)),gate=gate,character=character)
            return {"spoken":bool(ok)}
    except Exception:
        # Never expose provider credentials or retry stale speech.
        pass
    return {"spoken":False}
