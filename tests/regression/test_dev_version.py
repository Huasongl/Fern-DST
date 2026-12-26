"""Check all user-visible version stamps against the mod manifest."""
from pathlib import Path
import re
import unittest


class DevVersion(unittest.TestCase):
    def test_team_version_matches_runtime_and_docs(self):
        root = Path(__file__).resolve().parents[2]
        mod = root / "Fern-DST/mods/team_capabilities"
        manifest = (mod / "modinfo.lua").read_text(encoding="utf-8")
        match = re.search(r'^version\s*=\s*"(\d+\.\d+\.\d+)"', manifest, re.MULTILINE)
        self.assertIsNotNone(match)
        version = match.group(1)
        for path in (mod / "modmain.lua", root / "Fern-DST/python/mcp_server/companion_server.py"):
            with self.subTest(file=path.name):
                self.assertRegex(path.read_text(encoding="utf-8"), rf'\bversion\s*=\s*"{re.escape(version)}"')
        self.assertIn(f"**{version}**", (root / "README.md").read_text(encoding="utf-8"))
        newest = next(line for line in (root / "CHANGELOG.md").read_text(encoding="utf-8").splitlines()
                      if line.startswith("## "))
        self.assertIn(version, newest)
