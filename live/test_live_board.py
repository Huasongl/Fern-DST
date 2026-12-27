"""Exercise the browser source with a temporary save and event log."""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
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
