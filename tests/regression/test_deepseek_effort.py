import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from team_capabilities.planning.model_backend import _invoke_openai_api
from team_capabilities.runtime import configure_brain
from team_capabilities.runtime.buddy_config import VALID_SLOTS, backend_for, load_config


class DeepSeekEffort(TestCase):
    def test_switch_both_model_and_effort_on_all_slots(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "team_config.json"
            cfg = dict(default_backend=dict(type="codex", effort="medium"),
                       buddies={s: dict(backend=dict(type="agy", model="gemini-4-neon-medium",
                                                    effort="medium")) for s in VALID_SLOTS})
            for override, expected in ((None, "high"), ("low", "low")):
                configure_brain.apply(cfg, "deepseek", effort=override)
                path.write_text(json.dumps(cfg), encoding="utf8")
                loaded = load_config(path)
                for s in VALID_SLOTS:
                    spec = backend_for(s, loaded)
                    self.assertEqual((spec["type"], spec["model"], spec["effort"]),
                                     ("deepseek", "deepseek-flash", expected))

    @patch.dict(os.environ, {"TEST_ONLY_KEY": "offline"})
    @patch("urllib.request.urlopen")
    def test_only_deepseek_receives_reasoning_effort(self, mock):
        mock.return_value.__enter__.return_value.read.return_value = (
            b'{"choices":[{"message":{"content":"{}"}}]}')
        for provider, override, expected in (("deepseek", None, "high"), ("deepseek", "none", "none"),
                                             ("openai", "high", None)):
            spec = dict(type=provider, model="test", api_key_env="TEST_ONLY_KEY",
                        api_url="https://example.invalid", effort=override)
            _invoke_openai_api("offline", spec, None)
            body = json.loads(mock.call_args.args[0].data)
            self.assertEqual(body.get("reasoning_effort"), expected)
            if provider == "openai":
                self.assertNotIn("reasoning_effort", body)
