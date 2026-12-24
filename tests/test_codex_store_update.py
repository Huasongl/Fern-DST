import unittest
from unittest.mock import patch

from team_capabilities.planning.model_backend import resolve_codex


class StoreUpdate(unittest.TestCase):
    old = r"C:\Program Files\WindowsApps\OpenAI.Codex_1.2.3.4_x64__2p2nqsd0c76g0\app\resources\codex.exe"
    new = old.replace("1.2.3.4","1.2.3.5")

    def test_same_package_after_upgrade(self):
        with patch("shutil.which",side_effect=[None,self.new]):
            self.assertEqual(resolve_codex(self.old),self.new)

    def test_stale_steam_path(self):
        with patch("shutil.which",return_value=None), patch(
                "team_capabilities.planning.model_backend._registered_codex",return_value=self.new) as registered:
            self.assertEqual(resolve_codex(self.old),self.new)
            self.assertEqual(resolve_codex(None),self.new)
            self.assertIsNone(resolve_codex(r"C:\custom\codex.exe"))
            self.assertEqual(registered.call_count,2)
            registered.return_value=self.new.replace("x64","arm64")
            self.assertIsNone(resolve_codex(self.old))

    def test_no_substitute_for_explicit_tool(self):
        with patch("shutil.which",return_value=None) as which:
            self.assertIsNone(resolve_codex(r"C:\custom\codex.exe"))
            which.assert_called_once()
        with patch("shutil.which",side_effect=[None,r"C:\tmp\codex.exe"]):
            self.assertIsNone(resolve_codex(self.old))
        with patch("shutil.which",return_value=self.old):
            self.assertEqual(resolve_codex(self.old),self.old)
