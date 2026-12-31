import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from team_capabilities.lab import night_reflection as nr


class NightReflectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.run = Path(temp.name)
        self.server = self.run / "server"
        self.client = self.run / "client"
        self.server.write_bytes(b"Loading world: session/abc/11\nServer Paused\n")
        self.client.write_bytes(b"[FernDailyReview] pause_requested day=9\n")
        self.memory = self.run / "memory"
        self.sessions = nr.api.SessionStore(root=self.memory)
        self.cfg = {"default_backend": {"type": "codex"}, "buddies": {}}
        self.roles = self.run / "roles" / hashlib.sha256(b"abc").hexdigest()[:16]
        self.roles.mkdir(parents=True)
        self.ids = {}
        for slot, character in (("buddy1", "wendy"), ("buddy2", "wickerbottom")):
            self.cfg["buddies"][slot] = {"character": character, "backend": {"type": "codex"}}
            self.ids[slot] = str(uuid4())
            self.sessions.save("abc", "codex", "companion_" + slot, self.ids[slot])
            row = dict(prefab=character, inventory={"log": 3}, tasks=["ignore_me"])
            (self.roles / (slot + ".json")).write_text(json.dumps({"recent": [row]}))
        self.config = self.run / "team_config.json"
        self.config.write_text(json.dumps(self.cfg))

    def collect(self):
        return nr.collect(self.run, self.server, self.client, "abc", 9, memory=self.memory)

    @patch.object(nr, "ask")
    def test_no_historical_pause_or_wrong_world(self, ask):
        for bad in (b"Server Unpaused", b"Loading world: session/def/11\nServer Paused"):
            self.server.write_bytes(self.server.read_bytes() + bad + b"\n")
            with self.assertRaises(ValueError):
                self.collect()
        self.server.write_bytes(b"Loading world: session/abc/11\nServer Paused\n")
        self.client.write_bytes(self.client.read_bytes() + b"[FernDailyReview] armed\n")
        with self.assertRaises(ValueError):
            self.collect()
        ask.assert_not_called()

    @patch.object(nr, "ask")
    def test_same_pause_once_and_rollback_separate(self, ask):
        ask.return_value = dict.fromkeys(nr.FIELDS, "ok")
        first = self.collect()
        self.assertEqual(first, self.collect())
        self.assertEqual(ask.call_count, 2)
        for _, sid, prompt in (call.args for call in ask.call_args_list):
            slot = next(k for k, v in self.ids.items() if v == sid)
            self.assertIn("你是" + slot, prompt)
            self.assertNotIn("ignore_me", prompt)
        self.client.write_bytes(self.client.read_bytes() + b"[FernDailyReview] pause_requested day=9\n")
        self.assertNotEqual(first["pause"], self.collect()["pause"])
        self.assertEqual(ask.call_count, 4)

    @patch.object(nr, "ask", side_effect=TimeoutError)
    def test_missing_session_and_timeout(self, ask):
        (self.roles / "buddy1.json").unlink()
        result = self.collect()["reports"]
        self.assertIn("unavailable", result["buddy1"])
        self.assertEqual(result["buddy2"], {"unavailable": "TimeoutError"})
        self.assertEqual(ask.call_count, 1)

    @patch.object(nr, "backend_class")
    def test_never_accept_assignment_or_replacement_session(self, backend):
        strategy = backend.return_value.return_value.team_strategy
        for text, sid in [('{"assignments": {}}', "original"),
                          (json.dumps(dict.fromkeys(nr.FIELDS, "ok")), "new")]:
            strategy.return_value = text, sid, {}
            with self.assertRaises(ValueError):
                nr.ask({}, "original", "prompt")
