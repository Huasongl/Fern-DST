"""Exercise moved installations without accessing the real Steam or startup folders."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from autostart import install
from team_capabilities import paths
from team_capabilities.observability.status_dashboard import resolve_runtime_dir
from team_capabilities.perception import buddy_experience
from team_capabilities.voice import party


class RuntimeLocationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.repo = self.base / "自选目录" / "team checkout"
        self.host = self.repo / "autostart"
        self.host.mkdir(parents=True)
        self.local = self.base / "local"
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.local),
                                     DST_BUDDY_STATE="", DST_BUDDY_HOME=""))
        self.enterContext(patch.object(paths, "PROJECT_ROOT", self.repo))
        self.enterContext(patch.object(install, "HERE", self.host))
        self.enterContext(patch.object(install, "BUNDLE", self.host / "runtime"))

    def test_runtime_follows_checkout_even_from_another_cwd(self):
        self.assertEqual(resolve_runtime_dir(), self.repo)
        self.assertEqual(party.default_folder(), self.repo / "role_state")
        self.assertEqual(buddy_experience.folder(), self.repo / "decision_history")
        self.assertFalse(self.local.exists())

    def test_lab_can_override_home_and_role_state(self):
        lab = self.base / "lab"
        os.environ["DST_BUDDY_HOME"] = str(lab)
        self.assertEqual(party.default_folder(), lab / "role_state")
        self.assertEqual(buddy_experience.folder(), lab / "decision_history")
        self.assertEqual(resolve_runtime_dir(), lab)
        self.assertEqual(resolve_runtime_dir(self.repo), self.repo)
        state = self.base / "other" / "roles"
        os.environ["DST_BUDDY_STATE"] = str(state)
        self.assertEqual(party.default_folder(), state)
        self.assertEqual(buddy_experience.folder(), state.parent / "decision_history")

    @patch.object(install, "remove")
    @patch.object(install, "setup")
    @patch.object(install, "find_game")
    def test_checkout_and_workshop_use_distinct_install_targets(self, find_game, setup, remove):
        with patch.object(install, "os", SimpleNamespace(name="nt", environ=os.environ)):
            for bundle, expected in [(False, self.repo), (True, self.local / "Fern-DST-Team")]:
                if bundle:
                    install.BUNDLE.mkdir()
                with patch("sys.argv", ["install.py"]):
                    install.main()
                setup.assert_called_with(expected, find_game.return_value)
                with patch("sys.argv", ["install.py", "--remove"]):
                    install.main()
                remove.assert_called_with(expected)

    @patch("builtins.print")
    @patch.object(install, "stop")
    @patch.object(install, "shortcut")
    def test_remove_keeps_tracked_helper_but_cleans_bundle_copy(self, shortcut, stop, output):
        for portable in (False, True):
            helper = self.host / "buddy_wake.py"
            helper.write_text("# helper", encoding="utf-8")
            state = dict(game=str(self.base / "game"), layout=2, portable=portable, files={})
            record = self.host / "installed.json"
            record.write_text(json.dumps(state), encoding="utf-8")
            install.remove(self.repo)
            self.assertEqual(helper.is_file(), not portable)
            self.assertFalse(record.exists())
