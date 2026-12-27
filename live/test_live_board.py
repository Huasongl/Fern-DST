"""Exercise the browser source with a temporary save and event log."""

import json
import sqlite3
import tempfile
import unittest
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread
from unittest.mock import patch

import live_board as board


class BoardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.cfg = json.loads((board.root / "live_round.example.json").read_text("utf8"))
        self.enterContext(patch.multiple(board, root=root, repo=root, saves=root))
        master = root / self.cfg["cluster"] / "Master"
        session = master / "save/session" / self.cfg["session"]
        session.mkdir(parents=True)
        (session / "0001.meta").write_text("cycles=3")
        self.log = master / "server_log.txt"
        self.log.write_text("Server Paused")
        db = root / "decision_history/decisions.sqlite3"
        db.parent.mkdir()
        con = sqlite3.connect(db)
        self.addCleanup(con.close)
        con.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, world, actor, kind, detail, utc, action)")
        for i in range(1, 5):
            detail = {"hunger": 10 * i, "inventory": {"rocks": 3}}
            con.execute("INSERT INTO events VALUES (NULL, ?, ?, 'observed_board', ?, NULL, NULL)",
                        (self.cfg["world"], f"buddy{i}", json.dumps(detail)))
        con.commit()
        self.con = con

    def current(self, **kwargs):
        (board.root / "live_round.json").write_text(json.dumps(self.cfg), encoding="utf8")
        return board.state(**kwargs)

    def assert_portrait(self, state, idle, coding, label):
        self.assertIs(state["portrait"], True)
        self.assertEqual(state["portrait_idle"], idle)
        self.assertEqual(state["portrait_coding"], coding)
        self.assertEqual(state["host_label"], label)

    def test_default_host(self):
        expected = ("/host.png", "/host-coding.png", "小克·房主")
        self.assert_portrait(board.preview_state({}), *expected)
        self.assert_portrait(self.current(), *expected)
        for host in ("wickerbottom", "../other", []):
            with self.subTest(host=host), patch.dict(self.cfg, host=host):
                self.assert_portrait(self.current(), *expected)

    def test_selected_host(self):
        for host, label in (("wendy", "肥鱼·房主"), ("winona", "阿吉·房主"), ("wathgrithr", "小妮·房主")):
            with self.subTest(host=host), patch.dict(self.cfg, host=host):
                expected = (f"/{host}-host.png", f"/{host}-coding.png", label)
                self.assert_portrait(self.current(), *expected)
                self.assert_portrait(board.preview_state({}), *expected)

    def test_portrait_routes(self):
        server = self.enterContext(board.ThreadingHTTPServer(("127.0.0.1", 0), board.Handler))
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        client = HTTPConnection(*server.server_address, timeout=5)
        self.addCleanup(client.close)

        for path in (
            "/host.png", "/host-coding.png",
            "/wendy-host.png", "/wendy-coding.png",
            "/winona-host.png", "/winona-coding.png",
            "/wathgrithr-host.png", "/wathgrithr-coding.png",
        ):
            with self.subTest(path=path):
                client.request("GET", path)
                with client.getresponse() as response:
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.getheader("Content-Type"), "image/png")
                    data = response.read()
                    self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
                    self.assertEqual(data, (board.assets / path[1:]).read_bytes())
        for path in ("/other.png", "/assets/host.png", "/../live_board.py", "/%2e%2e/host.png"):
            with self.subTest(path=path):
                client.request("GET", path)
                with client.getresponse() as response:
                    self.assertEqual(response.status, 404)

    def test_review(self):
        state = self.current()
        self.assertEqual(state["phase"], "暂停中")
        self.assertEqual([row[2] for row in state["rows"]], [20, 10, 30, 40])
        self.assertEqual(state["today"][2][1], "12/21")
        self.assertEqual(len(state["fixes"]), 3)
        self.cfg["phase"] = "review"
        self.assertEqual(self.current()["phase"], "复盘中")
        self.log.write_text("Server Paused\nServer Unpaused")
        self.assertEqual(self.current(require_paused=True), {})
        self.assertEqual(self.current()["phase"], "进行中")

    def test_previous_run(self):
        self.cfg["run"] += 1
        self.assertEqual(self.current()["fixes"], [])
        self.cfg["start"] = 5
        self.assertEqual(self.current(), {})

    def test_other_save_hidden(self):
        for field in ("cluster", "session", "world"):
            with self.subTest(field=field), patch.dict(self.cfg, {field: "other"}):
                self.assertEqual(self.current(), {})

    def test_confirmed_build_only(self):
        def event(kind, detail):
            self.con.execute("INSERT INTO events VALUES (NULL, ?, 'buddy1', ?, ?, NULL, 123)",
                             (self.cfg["world"], kind, json.dumps(detail)))
            self.con.commit()

        event("action_queued", {"op": "place", "args": {"recipe_id": "cookpot"}})
        self.assertFalse(self.current()["today"][0][2])
        event("action_result", {"reason": "new_structure_observed"})
        self.assertTrue(self.current()["today"][0][2])
        self.assertEqual(self.current()["today"][2][1], "21/21")


if __name__ == "__main__":
    unittest.main()
