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


    def test_foreground_pause_reads_live_roles_and_rejects_old_copy(self):
        import os
        notice = self.run / "reflections" / (nr.pause_key(self.server, self.client,"abc",9) + ".notice")
        notice.parent.mkdir(exist_ok=True)
        notice.touch()
        root = self.run / "live"
        dest = root / self.roles.name
        dest.mkdir(parents=True)
        for slot in self.ids:
            actor = json.loads((self.roles / (slot + ".json")).read_text())
            actor["recent"][-1].update(inventory={}, hunger=0)
            path = dest / (slot + ".json")
            path.write_text(json.dumps(actor))
            if slot == "buddy2":
                os.utime(path, (1, 1))
        with patch.object(nr,"role_state_dir",return_value=root), patch.object(
                nr.api, "SessionStore",return_value=self.sessions), patch.object(
                nr, "ask",return_value=dict.fromkeys(nr.FIELDS,"ok")) as ask:
            result = nr.collect(self.run,self.server,self.client,"abc",9)
        self.assertEqual(result["observed"]["buddy1"]["inventory"],{})
        self.assertNotIn("buddy2",result["observed"])
        self.assertIn("unavailable",result["reports"]["buddy2"])
        self.assertEqual(ask.call_count,1)

    def test_duo_independent_review_once_with_usage(self):
        from team_capabilities.lab.duo import reflect_duo
        from shutil import copytree
        copytree(self.memory, self.run / "Fern-DST/data/agent_memory")
        review=dict(day=9,world="abc",garden={},players={
            k:dict(end={"inventory":{}, "health":100}) for k in self.ids})
        def response(spec, sid, prompt, usage):
            usage.update(input_tokens=120,output_tokens=20)
            return dict.fromkeys(nr.FIELDS, "ok")
        totals={s:dict(input_tokens=100,output_tokens=15) for s in self.ids.values()}
        with patch.object(nr, "ask", side_effect=response) as ask:
            with self.assertRaises(RuntimeError):
                reflect_duo(self.run,review,totals,lambda: False)
            ask.assert_not_called()
            r=reflect_duo(self.run,review,totals,lambda: True)
            self.assertEqual(r,reflect_duo(self.run,review,totals,lambda: True))
            self.assertEqual(ask.call_count,2)
            self.assertEqual({c.args[1] for c in ask.call_args_list},set(self.ids.values()))
            self.assertEqual(r["usage"]["buddy1"],dict(input_tokens=20,output_tokens=5))
            review["day"]=10
            ask.side_effect=TimeoutError()
            self.assertEqual(reflect_duo(self.run,review,totals,lambda: True)["reports"]["buddy2"],
                             dict(unavailable="TimeoutError"))

    def collect(self):
        return nr.collect(self.run, self.server, self.client, "abc", 9, memory=self.memory)

    def review(self):
        return nr.review_night(self.run, self.server, self.client, "abc", 9, memory=self.memory)

    @patch.object(nr, "ask", return_value=dict.fromkeys(nr.FIELDS, "ok"))
    def test_review_uses_the_actors_current_provider_session(self, ask):
        sid = str(uuid4())
        self.sessions.save("abc", "agy", "companion_buddy1", sid)
        self.cfg["buddies"]["buddy1"]["backend"] = dict(type="agy", model="gemini-4-neon-high")
        self.config.write_text(json.dumps(self.cfg))
        result = self.collect()
        self.assertEqual(result["reports"]["buddy1"]["choice"], "ok")
        self.assertEqual({(c.args[0]["type"], c.args[1]) for c in ask.call_args_list},
                         {("agy", sid), ("codex", self.ids["buddy2"])})

    @patch.object(nr, "ask")
    def test_only_failed_actor_retried_once_even_after_restart(self, ask):
        seen = []
        def answer(spec, sid, prompt):
            seen.append(sid)
            if sid == self.ids["buddy2"] and seen.count(sid) == 1:
                raise RuntimeError("busy")
            return dict.fromkeys(nr.FIELDS, "ok")
        ask.side_effect = answer
        first = self.collect()
        self.assertIn("unavailable", first["reports"]["buddy2"])
        fixed = self.review()
        self.assertEqual(fixed["reports"]["buddy1"], first["reports"]["buddy1"])
        self.assertEqual(fixed["reports"]["buddy2"]["result"], "ok")
        self.assertEqual(fixed, self.review())
        self.assertEqual(seen.count(self.ids["buddy1"]), 1)
        self.assertEqual(seen.count(self.ids["buddy2"]), 2)

    @patch.object(nr, "ask", side_effect=TimeoutError)
    def test_cannot_retry_forever_or_mix_sessions(self, ask):
        self.collect()
        self.sessions.save("abc", "codex", "companion_buddy2", str(uuid4()))
        with self.assertRaises(ValueError):
            self.review()
        self.assertEqual(ask.call_count, 2)
        self.sessions.save("abc", "codex", "companion_buddy2", self.ids["buddy2"])
        self.assertEqual(self.review(), self.review())
        self.assertEqual(ask.call_count, 4)

    @patch.object(nr, "ask", side_effect=RuntimeError)
    def test_retry_does_not_overwrite_old_review_after_resume(self, ask):
        first = self.collect()
        def resume(spec, sid, prompt):
            self.server.write_bytes(self.server.read_bytes() + b"Server Unpaused\n")
            return dict.fromkeys(nr.FIELDS, "ok")
        ask.side_effect = resume
        with self.assertRaises(ValueError):
            self.review()
        saved = next((self.run / "reflections").glob("*.json"))
        self.assertEqual(json.loads(saved.read_text(encoding="utf8")), first)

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

    def test_manual_repause_cannot_reuse_review_request(self):
        self.client.write_bytes(self.client.read_bytes() + b"Server Paused\nServer Unpaused\nServer Paused\n")
        self.server.write_bytes(self.server.read_bytes() + b"Server Unpaused\nServer Paused\n")
        self.assertIsNone(nr.pause_key(self.server, self.client, "abc", 9))
        self.client.write_bytes(self.client.read_bytes() + b"[FernDailyReview] pause_requested day=10\nServer Paused\n")
        self.assertTrue(nr.pause_key(self.server, self.client, "abc", 10))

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
