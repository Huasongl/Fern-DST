"""Offline rehearsal: actual character identity, no devices or network."""
from unittest import TestCase
from unittest.mock import patch

from team_capabilities.voice.buddy_exchange import SoloRemarks, Table
from team_capabilities.voice.fish_game_voice import Speech
from team_capabilities.voice.fish_cloud import delivery


def actor(prefab, guid):
    return dict(ready=True, intent_version="v1",
                interaction=dict(mode="autonomous", enabled=True),
                observation=dict(bound=True, world=dict(world_id="world", phase="day"),
                                 buddy=dict(prefab=prefab, guid=guid, health=100, health_max=125, hunger=70,
                                            hunger_max=150, sanity=134, sanity_max=250)))


class WickerbottomSpeech(TestCase):
    def test_solo_can_react_without_waiting_but_not_repeat(self):
        remarks = SoloRemarks()
        row = actor("wickerbottom", 7)
        snap = dict(members={"buddy1": row})
        remarks.update(snap)
        remarks.sent("一头。", 100)
        self.assertTrue(remarks.allow("其他几位就送到这儿吧。", 101))
        self.assertFalse(remarks.allow("一头！", 102))
        row["observation"]["escape"] = True
        remarks.update(snap)
        self.assertFalse(remarks.allow("好看。", 103))
        row["observation"]["escape"] = False
        row["observation"]["buddy"]["prefab"] = "wendy"
        remarks.update(snap)
        remarks.sent("一头。", 105)
        self.assertFalse(remarks.allow("我再看看。", 106))

    @patch("team_capabilities.voice.buddy_exchange.post")
    def test_team_new_events_and_danger(self, post):
        channel = Table()
        rows = {"buddy1":actor("wickerbottom", 9), "buddy2":actor("wendy", 7)}
        with patch("team_capabilities.voice.buddy_exchange.time.monotonic", return_value=120):
            channel.update(dict(members=rows))
            channel.said("buddy1", "看见牛角了。")
            self.assertTrue(channel.allow("buddy1", "捡到了！", None))
            self.assertFalse(channel.allow("buddy1", "看见牛角了！", None))
            self.assertEqual(channel.read(["buddy1"])["近期已聊，可少说"], [])
            channel.said("buddy1", "来拿牛角。")
            self.assertTrue(channel.allow("buddy1", "给你留了肉。", None))
            rows["buddy1"]["observation"]["escape"] = True
            channel.update(dict(members=rows))
            self.assertFalse(channel.allow("buddy1", "好看。", None))
            self.assertTrue(channel.allow("buddy1", "快跑！", None))
            channel.said("buddy1", "快跑！")
            self.assertTrue(channel.allow("buddy1", "别过来，有猎犬！", None))
            channel.update(dict(members=rows, paused=True))
            self.assertFalse(channel.allow("buddy1", "快撤！", None))

    def test_reading_preserves_selected_voice_and_uses_live_character(self):
        self.assertIn("惊喜",delivery("Tina", character="wickerbottom"))
        self.assertIn("急切",delivery("Tina", character="wickerbottom",urgent=True))
        self.assertEqual(delivery("Kiki", character="wickerbottom"),"自然的粤语")
        self.assertEqual(delivery("Tina", character="wendy"),delivery("Tina"))
        self.assertIn("哭腔",delivery("Tina", wistful=True))

    @patch.dict("os.environ", TEAM_CAPABILITIES_TEXT_ONLY="0")
    @patch("team_capabilities.voice.speech_cost.SpeechMeter")
    def test_follow_up_does_not_cut_off_speaker_but_warning_can(self, meter):
        speech = Speech()
        k = "buddy1"
        rows = {k:actor("wickerbottom",9)}
        speech.state(dict(members=rows))
        speech.push(k,"我再数数。")
        first = speech.pending.pop(k)
        speech.push(k,"还真是一头。")
        self.assertTrue(speech.valid(k, first[3]))
        speech.push(k,"快跑！",urgent=True)
        self.assertFalse(speech.valid(k, first[3]))
        speech.push(k,"试试帽子。")
        self.assertEqual(speech.pending[k][1],"快跑！")
        rows[k]["observation"]["buddy"]["prefab"]="wendy"
        speech.state(dict(members=rows))
        self.assertFalse(speech.pending)
        self.assertFalse(speech.valid(k, first[3]))
