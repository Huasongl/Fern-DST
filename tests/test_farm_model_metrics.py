import json
import tempfile
import unittest
from pathlib import Path

from team_capabilities.observability.model_metrics import summarize, _turns, format_markdown


def call(slot, value, resume=True, backend="codex"):
    return dict(world_id="farm", slots=[slot], backend=backend, session_mode="persistent",
                resumed=resume, ok=True, usage=dict(input_tokens=value, cache_read_tokens=value//2,
                                                   output_tokens=value//10))


class SessionUsage(unittest.TestCase):
    def test_separate_roles_and_time_boundary(self):
        calls = [call("a", 10, False), call("b", 30, False), call("a", 60), call("b", 70),
                 call("a", 20, False)]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "calls"
            path.write_text("\n".join(json.dumps(dict(row, utc=f"2026-01-01T00:00:0{i}+00:00"))
                                      for i,row in enumerate(calls)), encoding="utf8")
            rep = summarize(path, world_id="farm", since="2026-01-01T00:00:02+00:00")
            self.assertEqual(rep["total_calls"], 3)
            self.assertEqual(rep["by_slot"]["a"]["tokens"]["input_tokens"], 70)
            self.assertEqual(rep["by_slot"]["a"]["uncached_input_tokens"], 35)
            self.assertEqual(rep["by_slot"]["b"]["tokens"]["input_tokens"], 40)
            self.assertIn("缓存命中", format_markdown(rep))

    def test_incomplete_or_reset_counter(self):
        turns = list(_turns([call("a", 200), call("a", 180), call("a", 250), call("a", 30, backend="api")]))
        self.assertEqual([row["usage"].get("input_tokens") for row in turns], [None,None,70,30])
