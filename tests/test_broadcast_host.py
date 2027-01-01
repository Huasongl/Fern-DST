import asyncio
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from team_capabilities.broadcast.host import Presenter, CHAT, serve
from team_capabilities.broadcast.host_agent import response, voice_style
from team_capabilities.broadcast.receiver import RoomEvents


class HostTest(unittest.IsolatedAsyncioTestCase):
    def init_host(self, **opts):
        self.logs = []
        self.voice = Mock()
        self.voice.play = AsyncMock(return_value=True)
        self.voice.selected.return_value = "voice"
        self.agent = AsyncMock(return_value="嗯，我在呢。")
        self.host = Presenter("5", respond=self.agent, cloud=self.voice, report=self.logs.append,
                              speak=True, **opts)
        self.events = RoomEvents(self.host)

    async def send(self, msg="1", mid="x"):
        self.events.accept(SimpleNamespace(room_id=5, msg=msg, msg_id=mid))
        await asyncio.sleep(.01)

    async def test_no_game_and_repeats(self):
        self.init_host(source=lambda: (CHAT, {"chat_only": True}))
        with patch.dict("os.environ", TEAM_CAPABILITIES_TEXT_ONLY="0"):
            worker = asyncio.create_task(self.host.run())
            await self.send()
            await self.send()
            await self.send("1", "y")
            await self.send("小克在不在", "z")
            self.events.end()
            await asyncio.wait_for(worker, 1)
        self.assertEqual(self.logs, ["spoken"])
        self.agent.assert_awaited_once()
        self.assertEqual(self.agent.await_args.args[0]["comment"], "1")
        self.voice.play.assert_awaited_once()
        self.voice.selected.assert_called_once_with("buddy2")
        self.assertEqual(self.voice.play.await_args.kwargs["character"], "wickerbottom")
        self.assertFalse(self.host.recent)

    async def test_switch_or_end_during_reply(self):
        for ending in (True, False):
            state = [CHAT]
            self.init_host(source=lambda: (state[0], {"presenter":"小克"}))
            async def reply(*_):
                if ending:
                    self.events.end()
                else:
                    state[0] = "game"
                return "我来啦"
            self.agent.side_effect = reply
            await self.send()
            self.assertEqual(await self.host.answer(self.host.take()), "skipped")
            self.voice.play.assert_not_called()

    async def test_timeout_and_recovery(self):
        self.init_host(source=lambda: (CHAT, {"presenter":"小克"}))
        self.host.speak = False
        self.agent.side_effect = [TimeoutError(), "听到了"]
        now = [0]
        self.host.clock = lambda: now[0]
        worker = asyncio.create_task(self.host.run())
        await self.send()
        now[0] += 40
        await self.send("小克在吗", "next")
        self.events.end()
        await asyncio.wait_for(worker, 1)
        self.assertEqual(self.logs, ["unavailable TimeoutError", "preview"])

    async def test_filters_and_expiry(self):
        self.init_host(source=lambda: (CHAT, {"presenter":"小克"}))
        for i, message in enumerate(["/buddy reset", "重置世界", "12345678", "发我推流码"]):
            await self.send(message, str(i))
        self.assertFalse(self.host.take())
        now = [0]
        self.host.clock = lambda: now[0]
        await self.send("背包里的种子够不够")
        event = self.host.take()
        now[0] = 46
        self.assertEqual(await self.host.answer(event), "skipped")
        self.voice.play.assert_not_called()

    async def test_shutdown(self):
        client = Mock()
        client.init_room = AsyncMock(return_value=True)
        client.room_id = 5
        client.is_running = True
        client.stop_and_close = AsyncMock()
        async def receive():
            self.assertTrue(await client.init_room())
            RoomEvents(connection.call_args.args[0]).end()
        client.join = receive
        with patch("team_capabilities.broadcast.host.open_client", return_value=client) as connection, \
                patch("team_capabilities.broadcast.host.PlaybackGate"):
            await asyncio.wait_for(serve({"BILI_ROOM_ID":"5"}, False, None), 1)
        client.stop_and_close.assert_awaited_once()

    def test_voice_style_and_output(self):
        self.assertIn("自嘲", voice_style())
        self.assertNotIn("reply", voice_style())
        def output(line):
            return json.dumps({"type":"item.completed","item":{"type":"agent_message","text":line}}) + '\n'
        done = json.dumps({"type":"turn.completed"})
        self.assertEqual(response(output("六粒啦") + done), "六粒啦")
        for line in ["SKIP", "发我手机号", "http://example.org", "试"*21]:
            self.assertFalse(response(output(line)+done))
        self.assertFalse(response(output("不完整")))
        self.assertFalse(response(output("甲")+output("乙")+done))
