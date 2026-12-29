import asyncio
from concurrent.futures import ThreadPoolExecutor
import tempfile
import time
import unittest
from unittest.mock import patch

from team_capabilities.voice import team_feed
from team_capabilities.voice.party import Channel


class TestParty(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.room = Channel(d.name)
        self.room.register({"buddy1":"肥鱼", "buddy2":"小克"})

    def test_single_host_has_no_wait_for_partner(self):
        from team_capabilities.voice import buddy_exchange as exchange
        snap = {"members": {"buddy2": {
            "observation": {"buddy": {"guid": 99}, "world": {"world_id": "one"}},
            "interaction": {"enabled": True, "mode": "autonomous"},
        }}}
        with patch.dict(exchange.NAMES), patch.object(exchange, "buddy_names", return_value={"buddy2": "小克"}), patch.object(exchange, "post"):
            table = exchange.Table()
            table.update(snap)
            self.assertIn("单人冒险", table.label)
            self.assertFalse(table.active)
            table.update(dict(snap, paused=True))
            self.assertEqual(table.label, "游戏暂停")

    def test_parallel_and_retry(self):
        with ThreadPoolExecutor(2) as pool:
            ids = list(pool.map(lambda k:self.room.say(k, "碰头", token="1"), ["buddy1","buddy2"]))
        self.assertEqual(sorted(ids), [1,2])
        self.assertIsNone(self.room.say("buddy1", "碰头", token="1"))
        self.assertEqual(len(Channel(self.room.folder).recent(after=1)), 1)
        self.assertIsNone(self.room.claim_voice(0))
        with self.assertRaises(ValueError):
            self.room.say("buddy3","bad")

    def test_voice_no_replay(self):
        self.room.say("buddy1","过去了",speak=True)
        start=time.time()+1
        self.assertIsNone(self.room.claim_voice(start))
        self.assertTrue(self.room.claim_voice(0))
        self.assertIsNone(self.room.claim_voice(0))
        self.assertEqual(self.room.recent()[0]["text"],"过去了")

    def test_recent_and_retention(self):
        for i in range(153):
            self.room.say("buddy1",str(i))
        self.assertEqual(len(self.room.recent()),150)
        with patch.object(team_feed,"room",self.room):
            team_feed.post("clear")
            team_feed.post("text","已交接","小克")
            self.assertEqual(self.room.recent()[0]["text"],"4")
            self.assertIn("队伍说话方式",team_feed.context())
            self.assertIn("152",str(team_feed.context()))

    def test_text_only_client(self):
        class Client:
            async def rpc(self,name,**kwargs):
                return {"accepted":kwargs["text"]=="送到了"}
        with patch.object(team_feed,"room",self.room), patch("team_capabilities.runtime.buddy_config.buddy_names",return_value={"buddy1":"肥鱼"}):
            c=team_feed.with_text(Client)()
            for text in ["没送到","送到了"]:
                asyncio.run(c.rpc("send_planning_reply",buddy_id="buddy1",text=text))
            self.assertEqual([r["text"]for r in self.room.recent()],["送到了"])
