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
    def test_active_goal_uses_task_evidence_not_role(self):
        action = {"_task":"a","op":"collect"}
        tasks = [{"id":"a","target":{"prefab":"twigs"}}]
        row = dict(prefab="winona",tasks=tasks)
        self.assertEqual(board.action_goal(row,action),"")
        tasks.append(dict(id="b",depends_on=["a"],status="blocked",target={"type":"structure","prefab":"cookpot"}))
        self.assertEqual(board.action_goal(row,action),"起锅")
        self.assertEqual(board.action_goal(row,dict(action,_task="old")),"")
        self.assertEqual(board.action_goal(row,dict(op="ignite_tree")),"起锅备炭")
        for kind,label in (("inventory","营地移栽"),("deploy","营地移栽"),("fertilize","移栽施肥")):
            garden=dict(tasks=[dict(id="plant",activity="分区移栽",target=dict(type=kind))])
            self.assertEqual(board.action_goal(garden,dict(op="work",_task="plant")),label)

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
        con.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, world, actor, kind, detail, utc, action, task)")
        for i in range(1, 5):
            detail = {"hunger": 10 * i, "inventory": {"rocks": 3}}
            con.execute("INSERT INTO events VALUES (NULL, ?, ?, 'observed_board', ?, NULL, NULL, NULL)",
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

    def test_wendy_solo_ready_then_play(self):
        self.cfg.update(host="wendy", solo=True, daily_plan=True, phase="ready")
        self.con.execute("DELETE FROM events WHERE actor='buddy1'")
        self.con.commit()
        state = self.current()
        self.assertEqual(state["rows"], [["肥鱼", "等待入场", None]])
        self.assertEqual(state["phase"], "准备中")
        self.assertEqual(state["challenge"], 40)
        self.con.execute("DELETE FROM events")
        detail = json.dumps({"hunger": 91, "inventory": {"rocks": 6}})
        self.con.execute("INSERT INTO events VALUES (NULL, ?, 'buddy1', 'observed_board', ?, NULL, NULL, NULL)",
                         (self.cfg["world"], detail))
        self.con.commit()
        state = self.current()
        self.assertEqual(state["phase"], "暂停中")
        self.assertEqual(len(state["rows"]), 1)
        self.assertEqual(state["rows"][0][2], 91)
        self.assertEqual(state["today"][0], ["温蒂单人挑战", "第 4 / 40 天", False])
        self.assertGreater(len(state["today"]), 1)
        self.assertTrue(all("小克" not in board.solo_goal(i) for i in range(1, 41)))

    def test_duo_uses_observed_slots(self):
        self.con.execute("DELETE FROM events WHERE actor IN ('buddy3', 'buddy4')")
        self.con.commit()
        self.cfg.update(host="wickerbottom", observed_only=True, solo=False)
        data = self.current()
        self.assertEqual([r[0] for r in data["rows"]], ["小克", "肥鱼"])
        self.assertEqual(set(data["vitals"]), {"小克", "肥鱼"})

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

    def test_first_dawn_and_ignition_receipts(self):
        self.assertEqual(set(board.daily_goals),set(range(1,11)))
        next(board.root.rglob("0001.meta")).write_text("return {clock={},seasons={}}")
        self.cfg.update(daily_plan=True)
        self.con.execute("UPDATE events SET detail=? WHERE actor='buddy2'",
                         (json.dumps(dict(health=0,sanity=96,hunger=7,inventory=dict(charcoal=2))),))
        for status in ("completed","completed","failed"):
            self.con.execute("INSERT INTO events VALUES(NULL,?,'buddy1','action_result',?,NULL,'fire1',NULL)",
                             (self.cfg["world"],json.dumps(dict(status=status,reason="tree_ignited"))))
        self.con.commit()
        s=self.current()
        self.assertEqual(s["goal"],board.daily_goals[1])
        self.assertEqual(s["vitals"]["小克"],dict(health=0,sanity=96))
        self.assertEqual([v[1] for v in s["today"]],["未见金子入包","待建","1 次","2/6 块"])

    def test_specific_milestones_and_actions(self):
        def event(kind, detail, action):
            self.con.execute("INSERT INTO events VALUES(NULL,?,'buddy1',?,?,NULL,?, 'mine')",
                             (self.cfg["world"],kind,json.dumps(detail),action))
            self.con.commit()
        clock=next(board.root.rglob("0001.meta"))
        clock.write_text("clock={}")
        event("observed_board",dict(inventory={"goldnugget":1}),1)
        event("observed_board",dict(inventory={},tasks=[dict(id="mine",target=dict(prefab="goldnugget"))]),2)
        event("action_queued",dict(op="work",args={}),3)
        self.assertEqual(self.current()["rows"][1][1],"挖金矿")
        event("action_queued",dict(op="search",args=dict(products=["flint","goldnugget"])),4)
        self.assertEqual(self.current()["rows"][1][1],"探矿")
        event("action_queued",dict(op="place",args=dict(recipe_id="researchlab")),5)
        self.assertEqual([v[2] for v in self.current()["today"]][:2],[True,False])
        event("action_result",dict(reason="new_structure_observed",status="completed"),5)
        self.assertTrue(self.current()["today"][1][2])
        clock.write_text("cycles=5")
        self.assertEqual(self.current()["today"],[["建二本","待建",False]])
        event("action_queued",dict(op="place",args=dict(recipe_id="researchlab2")),6)
        event("action_result",dict(reason="new_structure_observed",status="failed"),6)
        self.assertFalse(self.current()["today"][0][2])
        event("action_queued",dict(op="place",args=dict(recipe_id="researchlab2")),7)
        event("action_result",dict(reason="new_structure_observed",status="completed"),7)
        self.assertTrue(self.current()["today"][0][2])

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
            self.con.execute("INSERT INTO events VALUES (NULL, ?, 'buddy1', ?, ?, NULL, 123, NULL)",
                             (self.cfg["world"], kind, json.dumps(detail)))
            self.con.commit()

        event("action_queued", {"op": "place", "args": {"recipe_id": "cookpot"}})
        self.assertFalse(self.current()["today"][0][2])
        event("action_result", {"reason": "new_structure_observed"})
        self.assertTrue(self.current()["today"][0][2])
        self.assertEqual(self.current()["today"][2][1], "21/21")


if __name__ == "__main__":
    unittest.main()
