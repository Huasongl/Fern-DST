"""Exercise Fern's board submission and the shared chat gate without a live session."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Fern-DST/python"))

from mcp_agent.planning_client import PlanningClient
from team_capabilities.execution.fern_client import with_foraging
from team_capabilities.observability.dialogue import internal_reply, tail
from team_capabilities.voice.buddy_exchange import SoloRemarks
from team_capabilities.voice.fish_game_voice import with_speech


class ChatFilter(unittest.TestCase):
    def test_planner_messages(self):
        for text in (
            "已改为原地待命，避免使用不受支持的附近目标字段。",
            "收到，我将原地待命。", "我先原地待命，等你给出下一步明确指令。",
            "已安排获取斧头。", "已取消不可用建筑123的加油任务，改为原地待命。",
            "已改为使用现有火把或光源，不再重复制作火把。",
            "必须尽快修复本地 transfer_receipt_limit", "JSON 校验失败", "收到指令。",
        ):
            with self.subTest(text=text):
                self.assertTrue(internal_reply(text))

    def test_natural_lines(self):
        for text in (
            "两块怪物肉已经收到，先给米妮留着。", "我举着火把，原地等天亮。",
            "小心猎犬，快撤！", "帮我带点草回来好吗？", "已经到科学机器旁了，试做鱼竿。",
            "天黑前赶回火坑，烤蛙腿垫肚子。", "我先取消交接，赶紧往南找光。",
        ):
            with self.subTest(text=text):
                self.assertFalse(internal_reply(text))

    def test_old_notes_are_filtered_without_rewriting_them(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "test.txt"
            lines = [f"肥鱼说，找到第{i}块石头了" for i in range(6)]
            source = "\n".join(lines + ["肥鱼说，已安排获取斧头。"])
            path.write_text(source, encoding="utf8")
            self.assertEqual(tail(path), lines[-5:])
            self.assertEqual(path.read_text(encoding="utf8"), source)


class RecordingClient:
    _apply = PlanningClient._apply

    async def rpc(self, name, **kw):
        self.calls.append((name, kw))
        if name == "get_planning_state":
            return {"members": self.rows}
        return {"accepted": True, "versions": {"buddy1": "after"}}


def client(voice=False):
    cls = with_foraging(RecordingClient)
    if voice:
        cls = with_speech(cls)
    # Bypass all game, microphone, network and playback initializers.
    c = cls.__new__(cls)
    c.calls = []
    c.rows = {}
    c.versions = {"buddy1": "before"}
    c.remarks = SoloRemarks()
    c.instruction_slots = set()
    c.audio = Mock()
    return c


class ChatDispatch(unittest.IsolatedAsyncioTestCase):
    async def test_quiet_reply_keeps_board_and_does_not_consume_cooldown(self):
        c = client()
        c.remarks.slot, c.remarks.safe = "buddy1", True
        plan = dict(kind="task_board", tasks=[dict(id="t", type="stay")], reply="收到，我将原地待命。")
        await c._apply({"buddy1": {"intent_version": 1}}, {"buddy1": plan})
        self.assertEqual([n for n, _ in c.calls], ["submit_task_board", "get_planning_state"])
        self.assertEqual(c.calls[0][1]["board"]["assignments"]["buddy1"]["tasks"], plan["tasks"])
        await c.rpc("send_planning_reply", buddy_id="buddy1", text="肚子叫了，去烤蛙腿。")
        self.assertEqual(c.calls[-1][0], "send_planning_reply")

    async def test_silent_intent_keeps_action_without_chat_or_speech(self):
        for voice in (False, True):
            c = client(voice)
            plan = dict(kind="task_board", tasks=[dict(id="t", type="stay")], reply="（不说话）")
            await c._apply({"buddy1": {"intent_version": 1}}, {"buddy1": plan})
            self.assertEqual([n for n, _ in c.calls], ["submit_task_board", "get_planning_state"])
            c.audio.push.assert_not_called()

    async def test_strategy_and_voice_are_quiet_before_recording(self):
        c = client(voice=True)
        with patch("team_capabilities.observability.dialogue.remember") as remember:
            for planned in (True, False):
                result = await c.rpc("send_planning_reply", buddy_id="buddy1", text="已安排获取斧头。",
                                     _strategy_line=planned)
                self.assertTrue(result["quiet"])
            remember.assert_not_called()
        c.audio.push.assert_not_called()
        self.assertFalse(c.calls)

    async def test_only_player_terminal_receipts_bypass_the_gate(self):
        c = client()
        for mode in ("instruction", "autonomous"):
            c.rows = {"buddy1": {"interaction": {"mode": mode}}, "buddy2": {}}
            await c.rpc("get_planning_state")
            result = await c.rpc("send_planning_reply", buddy_id="buddy1",
                                 outcome="blocked", text="任务执行失败。")
            self.assertEqual(result["accepted"], mode == "instruction")
        result = await c.rpc("send_planning_reply", buddy_id="buddy1",
                             outcome="completed", text="任务已完成。")
        self.assertTrue(result["accepted"])
