"""Offline tests for event-driven external agent backends (Claude, Codex, DSH CLI/HTTP)."""
from __future__ import annotations

import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from mcp_agent.external_backends import ExternalAgentBackend, extract_json_object


def sample_companion_ctx():
    return {
        "interaction": {"mode": "instruction", "enabled": True, "revision": 1},
        "members": {
            "buddy1": {
                "name": "一号",
                "interaction": {"mode": "instruction", "enabled": True, "revision": 1, "instruction": "采两根草", "messages": []},
                "observation": {"capabilities": ["collect", "follow", "stay"], "world": {"day": 1, "phase": "day"}, "buddy": {"inventory": {}}},
            },
        },
        "request_ids": ["buddy1"],
    }


class ExternalBackendTests(unittest.TestCase):
    def test_extract_json_object_handles_fences_and_prose(self):
        self.assertEqual(extract_json_object('{"a": 1}'), {"a": 1})
        self.assertEqual(extract_json_object('```json\n{"a": 2}\n```'), {"a": 2})
        self.assertEqual(extract_json_object('Sure, here is the plan:\n{"a": 3}\nDone.'), {"a": 3})
        with self.assertRaises(ValueError):
            extract_json_object("no json here")

    def test_claude_backend_persists_session_and_resumes_per_world(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = ExternalAgentBackend("claude", role="companion", command="claude", model="sonnet", effort="low", memory_root=Path(tmp))
            cmds = []
            plan_json = json.dumps({"assignments": {"buddy1": {"reply": "我去采草。", "tasks": [{"type": "collect", "prefab": "cutgrass", "count": 2}]}}}, ensure_ascii=False)

            def fake_run(cmd, *, input_text=None, cancel=None, timeout=120, cwd=None):
                cmds.append((cmd, input_text))
                return 0, json.dumps({"session_id": "claude-sid-1", "result": f"```json\n{plan_json}\n```"}), ""

            ctx = sample_companion_ctx()
            with patch("mcp_agent.external_backends._run_cancellable", fake_run):
                res1 = backend.plan_companion(ctx, [], threading.Event(), world_id="world_1")
                res2 = backend.plan_companion(ctx, [], threading.Event(), world_id="world_1")

            self.assertEqual(res1["kind"], "team_plan")
            self.assertEqual(res2["kind"], "team_plan")
            self.assertNotIn("--resume", cmds[0][0])
            self.assertIn("--resume", cmds[1][0])
            self.assertIn("claude-sid-1", cmds[1][0])
            self.assertIn("--json-schema", cmds[0][0])
            self.assertIn("--model", cmds[0][0])
            self.assertIn("--effort", cmds[0][0])
            self.assertIn("low", cmds[0][0])
            self.assertIn("采两根草", cmds[0][1])

    def test_codex_backend_parses_jsonl_and_resumes_thread(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = ExternalAgentBackend("codex", role="companion", command="codex", effort="medium", memory_root=Path(tmp))
            cmds = []
            plan_json = json.dumps({"assignments": {"buddy1": {"reply": "收到。", "outcome": "reply"}}}, ensure_ascii=False)
            jsonl_out = "\n".join([
                json.dumps({"type": "thread.started", "thread_id": "codex-thread-9"}),
                json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": plan_json}}),
            ])

            def fake_run(cmd, *, input_text=None, cancel=None, timeout=120, cwd=None):
                cmds.append((cmd, input_text))
                return 0, jsonl_out, ""

            ctx = sample_companion_ctx()
            with patch("mcp_agent.external_backends._run_cancellable", fake_run):
                res1 = backend.plan_companion(ctx, [], threading.Event(), world_id="world_2")
                res2 = backend.plan_companion(ctx, [], threading.Event(), world_id="world_2")

            self.assertEqual(res1["assignments"][0]["plan"]["outcome"], "reply")
            self.assertEqual(res2["assignments"][0]["plan"]["outcome"], "reply")
            self.assertEqual(cmds[0][0][1:3], ["exec", "--json"])
            self.assertIn("--output-schema", cmds[0][0])
            self.assertIn('model_reasoning_effort="medium"', cmds[0][0])
            self.assertIn('model_reasoning_effort="medium"', cmds[1][0])
            self.assertEqual(cmds[1][0][1:5], ["exec", "resume", "--json", "-c"])
            self.assertEqual(cmds[0][0][-1], "-")
            self.assertIn("采两根草", cmds[0][1])

    def test_dsh_cli_and_dsh_http_backends(self):
        with tempfile.TemporaryDirectory() as tmp:
            dsh_cli = ExternalAgentBackend("dsh", role="companion", command="dsh-tui", memory_root=Path(tmp))
            plan_json = json.dumps({"assignments": {"buddy1": {"reply": "我去采草。", "tasks": [{"type": "collect", "prefab": "cutgrass", "count": 1}]}}}, ensure_ascii=False)
            cmds = []

            def fake_run(cmd, *, input_text=None, cancel=None, timeout=120, cwd=None):
                cmds.append((cmd, input_text))
                return 0, json.dumps({"schemaVersion": 1, "sessionId": "dsh-s1", "text": plan_json}), ""

            ctx = sample_companion_ctx()
            with patch("mcp_agent.external_backends._run_cancellable", fake_run):
                res = dsh_cli.plan_companion(ctx, [], threading.Event(), world_id="world_3")
                dsh_cli.plan_companion(ctx, [], threading.Event(), world_id="world_3")
            self.assertEqual(res["kind"], "team_plan")
            self.assertEqual(cmds[0][0][1:4], ["run", "--output-format", "json"])
            self.assertIn("--session-id", cmds[1][0])
            self.assertIn("dsh-s1", cmds[1][0])
            self.assertIn("采两根草", cmds[0][1])

            # Test dsh-http backend
            dsh_http = ExternalAgentBackend("dsh-http", role="companion", dsh_url="http://127.0.0.1:57787/mcp/dsh/api", memory_root=Path(tmp))
            seen_req = []

            class FakeResp:
                def __enter__(self):
                    return self
                def __exit__(self, *args):
                    return False
                def read(self):
                    return json.dumps({
                        "session_id": "dsh-http-7",
                        "plan": json.loads(plan_json),
                    }).encode("utf-8")

            def fake_urlopen(req, timeout=120):
                seen_req.append(json.loads(req.data.decode("utf-8")))
                return FakeResp()

            with patch("urllib.request.urlopen", fake_urlopen):
                reply = dsh_http.plan_companion(ctx, [], threading.Event(), world_id="world_3")
            self.assertEqual(reply["kind"], "team_plan")
            self.assertEqual(seen_req[0]["world_id"], "world_3")
            self.assertEqual(dsh_http.sessions.get("world_3", "dsh-http", "companion"), "dsh-http-7")

    def test_agy_backend_persists_conversation_and_parses_envelope(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = ExternalAgentBackend("agy", role="companion", command="agy", model="gemini-3-pro", effort="low", memory_root=Path(tmp))
            backend._agy_stream_supported = False
            cmds = []
            plan_json = json.dumps(
                {"assignments": {"buddy1": {"reply": "我去采草。", "tasks": [{"type": "collect", "prefab": "cutgrass", "count": 2}]}}},
                ensure_ascii=False,
            )

            def fake_run(cmd, *, input_text=None, cancel=None, timeout=120, cwd=None):
                prompt = cmd[cmd.index("-p") + 1]
                files = list((Path(tmp) / "tmp").glob("agy_prompt_*.txt"))
                if files:
                    self.assertEqual(len(files), 1)
                    self.assertIn(str(files[0]), prompt)
                    prompt = files[0].read_text(encoding="utf-8")
                self.assertIn("采两根草", prompt)
                cmds.append((cmd, input_text))
                return 0, json.dumps({
                    "conversation_id": "agy-conv-42",
                    "status": "SUCCESS",
                    "response": f"```json\n{plan_json}\n```",
                }), ""

            ctx = sample_companion_ctx()
            with patch("mcp_agent.external_backends._run_cancellable", fake_run):
                res1 = backend.plan_companion(ctx, [], threading.Event(), world_id="world_agy")
                res2 = backend.plan_companion(ctx, [], threading.Event(), world_id="world_agy")

            self.assertEqual(res1["kind"], "team_plan")
            self.assertEqual(res2["kind"], "team_plan")
            self.assertIn("--output-format", cmds[0][0])
            self.assertIn("json", cmds[0][0])
            self.assertIn("--json-schema", cmds[0][0])
            self.assertIn("--model", cmds[0][0])
            self.assertIn("gemini-3-pro", cmds[0][0])
            self.assertIn("--effort", cmds[0][0])
            self.assertIn("low", cmds[0][0])
            self.assertIn("-p", cmds[0][0])
            self.assertNotIn("--conversation", cmds[0][0])
            self.assertIn("--conversation", cmds[1][0])
            self.assertIn("agy-conv-42", cmds[1][0])
            self.assertEqual(list((Path(tmp) / "tmp").glob("agy_prompt_*.txt")), [])
            self.assertIsNone(cmds[0][1])
            self.assertEqual(backend.sessions.get("world_agy", "agy", "companion"), "agy-conv-42")
            # Temporary schema files must be cleaned up after invocation
            self.assertEqual(list((Path(tmp) / "tmp").glob("agy_schema_*.json")), [])

            # Verify structured_output envelope and non-success status handling
            def fake_structured(cmd, *, input_text=None, cancel=None, timeout=120, cwd=None):
                schema_path = Path(cmd[cmd.index("--json-schema") + 1])
                schema_obj = json.loads(schema_path.read_text(encoding="utf-8"))
                self.assertEqual(schema_obj["properties"]["assignments"]["required"], ["buddy1"])
                return 0, json.dumps({
                    "conversation_id": "agy-conv-42",
                    "status": "SUCCESS",
                    "structured_output": json.loads(plan_json),
                }), ""

            with patch("mcp_agent.external_backends._run_cancellable", fake_structured):
                res3 = backend.plan_companion(ctx, [], threading.Event(), world_id="world_agy")
            self.assertEqual(res3["kind"], "team_plan")

            def fake_failed(cmd, *, input_text=None, cancel=None, timeout=120, cwd=None):
                return 0, json.dumps({"conversation_id": "agy-conv-42", "status": "FAILED", "error": "quota"}), ""

            with patch("mcp_agent.external_backends._run_cancellable", fake_failed):
                with self.assertRaises(Exception) as err_ctx:
                    backend.plan_companion(ctx, [], threading.Event(), world_id="world_agy")
            self.assertIn("FAILED", str(err_ctx.exception))

    def test_external_backend_retries_once_on_schema_validation_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = ExternalAgentBackend("agy", role="companion", command="agy", memory_root=Path(tmp))
            backend._agy_stream_supported = False
            ctx = sample_companion_ctx()
            responses = [
                json.dumps({"assignments": {"buddy1": {"reply": "好的。", "tasks": [{"id": "bad", "type": "unknown_op"}]}}}),
                json.dumps({"assignments": {"buddy1": {"reply": "我去采草。", "tasks": [{"id": "g1", "type": "collect", "prefab": "cutgrass", "count": 2}]}}}),
            ]
            seen = []

            def fake_run(cmd, *, input_text=None, cancel=None, timeout=120, cwd=None):
                seen.append(cmd)
                return 0, json.dumps({"conversation_id": "agy-retry-1", "status": "SUCCESS", "response": responses[len(seen) - 1]}), ""

            with patch("mcp_agent.external_backends._run_cancellable", fake_run):
                res = backend.plan_companion(ctx, [], threading.Event(), world_id="world_retry")
            self.assertEqual(len(seen), 2)
            self.assertIn("--conversation", seen[1])
            self.assertIn("agy-retry-1", seen[1])
            self.assertEqual(res["kind"], "team_plan")

    def test_agy_persistent_stream_json_reuses_single_process(self):
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            worker_script = Path(tmp) / "fake_agy.py"
            worker_script.write_text(
                "import json, os, sys\n"
                "pid = os.getpid()\n"
                "print(json.dumps({'event': 'init', 'init': {'conversation_id': f'agy-live-{pid}'}}), flush=True)\n"
                "turn = 0\n"
                "for line in sys.stdin:\n"
                "    line = line.strip()\n"
                "    if not line:\n"
                "        continue\n"
                "    msg = json.loads(line)\n"
                "    assert msg.get('event') == 'user' and isinstance(msg['message']['content'], str)\n"
                "    turn += 1\n"
                "    plan = {'assignments': {'buddy1': {'reply': f'pid={pid} turn={turn}', 'tasks': [{'type': 'collect', 'prefab': 'cutgrass', 'count': turn}]}}}\n"
                "    print(json.dumps({'event': 'step_update', 'step_update': {'text_delta': 'working...'}}), flush=True)\n"
                "    print(json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'conversation_id': f'agy-live-{pid}', 'structured_output': plan}}), flush=True)\n",
                encoding="utf-8",
            )
            cmd_str = f'"{sys.executable}" "{worker_script}"'
            backend = ExternalAgentBackend("agy", role="companion", command=cmd_str, model="gemini-4-hydrogen", effort="low", memory_root=Path(tmp))
            try:
                ctx = sample_companion_ctx()
                res1 = backend.plan_companion(ctx, [], threading.Event(), world_id="world_stream")
                worker1 = backend._agy_worker
                res2 = backend.plan_companion(ctx, [], threading.Event(), world_id="world_stream")
                worker2 = backend._agy_worker
                self.assertIsNotNone(worker1)
                self.assertIs(worker1, worker2)
                self.assertIn("turn=1", res1["assignments"][0]["plan"]["reply"])
                self.assertIn("turn=2", res2["assignments"][0]["plan"]["reply"])
                self.assertEqual(res1["assignments"][0]["plan"]["reply"].split()[0], res2["assignments"][0]["plan"]["reply"].split()[0])
                self.assertTrue((backend.sessions.get("world_stream", "agy", "companion") or "").startswith("agy-live-"))
            finally:
                backend.close()
            self.assertEqual(list((Path(tmp) / "tmp").glob("agy_schema_*.json")), [])


if __name__ == "__main__":
    unittest.main()
