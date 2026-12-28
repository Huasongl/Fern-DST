"""Isolated integration check with the real Fern bridge and a stubbed CLI."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]


def exercise(character):
    sys.path.insert(0, str(BASE))
    sys.path.insert(0, str(BASE / "Fern-DST/python/tests"))
    from team_capabilities.lab.controller import LabController, prepare_lab, IdentityError

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        prepare_lab(root, character)
        from test_companion_team import single_member_state, state, TOKEN, CompanionTeamBridge
        from team_capabilities.runtime.buddy_config import buddy_slots, load_config
        from team_capabilities.runtime.buddy_roles import STORE
        from mcp_agent.agent_memory import DEFAULT_MEMORY_ROOT
        from common.paths import LOG_DIR
        from executor.region_resources import room_resources

        assert room_resources(), "Missing static biome lookup in isolated data root"
        assert buddy_slots() == ("buddy1",)
        assert load_config()["buddies"]["buddy1"]["character"] == character
        assert all(root in path.parents for path in (STORE, DEFAULT_MEMORY_ROOT, LOG_DIR))
        raw = state()
        raw["control"].update(mode="autonomous", goal="survive", messages=[], instruction=None)
        raw["companion"].update(buddy_id="buddy1", buddy_name=character, world={
            "world_id": "test", "phase": "day", "day": 1, "seconds_until_next_phase": 200, "season": "autumn",
        })
        raw["companion"]["buddy"].update(prefab=character, health=200, health_max=200, hunger=100,
                                         hunger_max=120, sanity=90, sanity_max=100)
        bridge = CompanionTeamBridge(TOKEN, clock=lambda: 0)
        payload = {"token": TOKEN, "session_id": "lab-test", "state": single_member_state(raw)}
        guide = root / "guide.md"
        guide.write_text("solo-guide", encoding="utf8")
        first = threading.Event()

        def mock_cli(cmd, *, input_text, cancel, **kwargs):
            assert "solo-guide" in input_text and character in input_text and "buddy2" not in input_text
            assert "--ephemeral" in cmd and "read-only" in cmd and "shell_tool" in cmd
            assert "resume" not in cmd and "mcp_servers={}" in cmd
            assert Path(kwargs["cwd"]) == root / "planner"
            if "night-review" not in input_text:
                first.set()
                assert cancel.wait(10)
                raise RuntimeError("superseded")
            task = dict(type="collect", prefab="cutgrass", count=2, id="grass")
            return 0, json.dumps({"assignments": {"buddy1": {"reply": "采草。", "tasks": [task]}}}), ""

        lab = LabController(bridge, character, root)
        raw["companion"]["buddy"]["prefab"] = "wilson"
        bridge.exchange({**payload, "sequence": 1})
        with unittest.TestCase().assertRaises(IdentityError):
            lab.start()
        raw["companion"]["buddy"]["prefab"] = character
        bridge.exchange({**payload, "sequence": 2})
        with patch("mcp_agent.external_backends._run_cancellable", side_effect=mock_cli), \
                patch("team_capabilities.planning.model_backend.resolve_codex", return_value="test-codex"):
            lab.start()
            try:
                assert first.wait(8), lab.error
                lab.pause()
                guide.write_text("solo-guide night-review", encoding="utf8")
                lab.resume()
                for sequence in range(3, 143):
                    time.sleep(.05)
                    commands = bridge.exchange({**payload, "sequence": sequence})["commands"]
                    if commands or lab.error:
                        break
                assert [(c["op"], c["buddy_id"]) for c in commands] == [("collect", "buddy1")], lab.error
                assert lab.snapshot()["members"]["buddy1"]["observation"]["buddy"]["prefab"] == character
                cmd = commands[0]
                receipt = dict(buddy_id=cmd["buddy_id"], id=cmd["id"], revision=cmd["revision"],
                               status="completed", reason="inventory_increased")
                raw["companion"]["buddy"]["inventory"] = {"cutgrass": 1}
                bridge.exchange({**payload, "sequence": sequence + 1, "results": [receipt]})
                for _ in range(60):
                    if '"action_result"' in (root / "controller.jsonl").read_text(encoding="utf8"):
                        break
                    time.sleep(.05)
            finally:
                lab.stop()
        assert lab.error is None
        records = [json.loads(s) for s in (root / "controller.jsonl").read_text(encoding="utf8").splitlines()]
        assert [r["source"] for r in records if r["event"] == "board"] == ["model"]
        actions = [r for r in records if r.get("action_id") == cmd["id"]]
        assert [r["event"] for r in actions] == ["action_queued", "action_result"], actions
        assert actions[0]["op"] == "collect" and actions[1]["reason"] == "inventory_increased"
        assert [r["event"] for r in records if r["event"].startswith("model_")] == [
            "model_start", "model_cancel", "model_start", "model_ok"]


class LabControllerTests(unittest.TestCase):
    def test_dawn_releases_completed_stay_without_interrupting_work(self):
        from team_capabilities.lab.controller import _release_finished_night
        from types import SimpleNamespace
        planner=SimpleNamespace(pending=None,handled={"buddy1":1},finished={"buddy1":1},
                                blocked_until={"buddy1":3},review_after={"buddy1":4})
        task=dict(status="done",target=dict(type="stay"))
        row=dict(ready=True,interaction=dict(mode="autonomous"),observation=dict(world=dict(day=8,phase="day")),
                 current_task_board=dict(day=7,tasks=[task]))
        self.assertFalse(_release_finished_night(planner,dict(row,active_task_id="a"),10))
        self.assertFalse(_release_finished_night(planner,dict(row,ready=False),10))
        planner.pending=True
        self.assertFalse(_release_finished_night(planner,row,10))
        planner.pending=None
        self.assertTrue(_release_finished_night(planner,row,10))
        self.assertFalse(planner.finished or planner.review_after or planner.handled or planner.blocked_until)
        self.assertFalse(_release_finished_night(planner,row,11))
        row["current_task_board"]["day"]=8
        self.assertFalse(_release_finished_night(planner,row,60))

    def test_member_errors_cannot_silently_consume_a_day(self):
        from team_capabilities.lab import controller
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            with patch.object(controller,"_PREPARED",(root,"wendy")):
                lab=controller.LabController(None,"wendy",root)
            lab._trace.parent.mkdir(parents=True)
            issue=json.dumps(dict(event="member_cycle_error",kind="KeyError",detail="transfer_key"))+"\n"
            ok=json.dumps(dict(event="action_result",status="completed"))+"\n"
            lab._trace.write_bytes((issue*29+ok+issue*29).encode())
            lab._drain_events()
            with lab._trace.open("ab") as f:
                f.write(issue.encode())
            with self.assertRaisesRegex(RuntimeError,"Repeated executor KeyError"):
                lab._drain_events()

    def test_isolated_autonomy_and_nightly_refresh(self):
        def run(role):
            return subprocess.run([sys.executable, "-B", "-X", "utf8", __file__, role], cwd=BASE,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf8", timeout=40)
        with ThreadPoolExecutor(max_workers=3) as workers:
            for result in workers.map(run, ("wendy", "wickerbottom", "wathgrithr")):
                self.assertEqual(result.returncode, 0, result.stdout[-1500:])


if __name__ == "__main__":
    exercise(sys.argv[1])
