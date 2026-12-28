import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

from autostart.package_mod import build, MOD, ROLES
from team_capabilities.planning.solo_build import solo_guide, skill_root


class PortableModTest(unittest.TestCase):
    def test_clean_install_without_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            archive = folder / 'mod.zip'
            build(archive)
            game = folder / "DST"
            base = folder / "controller"
            with ZipFile(archive) as z:
                self.assertFalse(any(set(Path(name).parts).intersection({
                    'logs','agent_memory','decision_history','team_config.json','venv',
                    'wake.key','jev_buddy_wake_key.lua','jev_companion_config.lua',
                    'cli.txt','role_state','__pycache__'}) for name in z.namelist()))
                z.extractall(game / "mods")
            mod = game / "mods/team_capabilities"
            spec = importlib.util.spec_from_file_location("isolated_installer", mod / "host/install.py")
            inst = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(inst)
            # Use this interpreter. Never touch the real game, helper, login items or CLI.
            inst.bootstrap = lambda path: Path(sys.executable)
            inst.install_runtime(base, game)
            self.assertFalse((base / ".agents").exists())
            self.assertEqual(skill_root(base), base / MOD / 'skills/play-dst')
            for role in ROLES:
                self.assertEqual(solo_guide(skill_root(base), role),
                                 solo_guide(Path('.agents/skills/play-dst'), role))
            self.assertIn("补齐续煮",solo_guide(skill_root(base),'wendy'))
            (base / "autostart").mkdir(exist_ok=True)
            (base / "autostart/game.txt").write_text(str(game), encoding="utf8")
            self.assertEqual(skill_root(base), mod / "skills/play-dst")
            self.assertTrue((base / "Fern-DST/data/worldgen_resources.json").is_file())
            self.assertFalse(json.loads((base / "voice.json").read_text())["enabled"])
            inst.finish_merge(base,game,'a'*64,True)
            before = (mod / 'scripts/jev_companion_config.lua').read_bytes()
            (mod / 'host/runtime/stray.py').write_text("raise RuntimeError")
            inst.install_runtime(base,game)
            self.assertEqual(before, (mod / 'scripts/jev_companion_config.lua').read_bytes())
            self.assertFalse((base / 'stray.py').exists())
            (mod / 'skills/play-dst/SKILL.md').write_text('broken')
            self.assertEqual(skill_root(base), base / MOD / "skills/play-dst")
            with self.assertRaises(RuntimeError):
                inst.install_runtime(base,game)
