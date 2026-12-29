"""Exercise the checkout installer without touching Steam, model accounts or login items."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from autostart import agent_install as agent
from autostart import install, package_mod
from team_capabilities.planning.solo_build import skill_root
from team_capabilities.runtime.buddy_config import backend_for, load_config


class AgentInstallTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name).resolve()
        self.base = folder / "Fern-DST-Team"
        self.game = folder / "游戏目录"
        (self.game / "mods").mkdir(parents=True)
        self.core = self.game / install.CORE
        self.user = folder / "home/.agents/skills/play-dst"
        shutil.copytree(agent.ROOT / ".agents", self.base / ".agents")
        shutil.copytree(agent.ROOT / package_mod.MOD, self.base / package_mod.MOD)
        shutil.copyfile(agent.ROOT / "team_config.example.json", self.base / "team_config.example.json")
        self.cfg = self.base / "team_config.json"
        self.mock(agent, "resolve_codex", return_value="codex.exe")
        self.login = self.mock(agent.subprocess, "run")
        self.login.return_value.returncode = 0
        self.running = self.mock(agent, "game_running", return_value=False)
        self.prepare = self.mock(agent, "prepare")
        self.mock(install, "alive", return_value=True)
        self.mock(install, "bootstrap", return_value=Path("python.exe"))
        self.mock(install, "HERE", self.base / "autostart")
        self.mock(install, "setup", side_effect=self.pair)

    def mock(self, obj, name, *args, **kw):
        p = patch.object(obj, name, *args, **kw)
        self.addCleanup(p.stop)
        return p.start()

    def pair(self, base, game):
        install.install_runtime(base, game)
        install.put(base / "autostart/game.txt", str(game))
        install.put(base / "autostart/wake.key", "b"*64)
        install.finish_merge(base, game, "b"*64, False)

    def test_check_install_repeat_verify(self):
        self.assertEqual(agent.run(self.base, self.game, mode="check")["status"], "preflight")
        self.prepare.assert_not_called()
        self.assertFalse(self.cfg.exists())
        self.assertFalse(self.core.exists())
        self.assertEqual(agent.run(self.base, self.game)["status"], "installed")
        self.assertEqual(skill_root(self.base), self.core / agent.SKILL)
        self.assertFalse(self.user.exists())
        self.assertIsNone(backend_for("buddy1", load_config(self.cfg))["model"])
        original = json.loads(self.cfg.read_text("utf8"))
        original["custom"] = True
        self.cfg.write_text(json.dumps(original), encoding="utf8")
        files = [self.cfg, self.base / "voice.json", self.base / "Fern-DST/logs/companion_bridge.json",
                 self.core / install.KEY, self.core / "scripts/jev_companion_config.lua"]
        before = [p.read_bytes() for p in files]
        agent.run(self.base, self.game, user_skill=self.user)
        self.assertEqual(before, [p.read_bytes() for p in files])
        self.assertTrue((self.user / "references/wendy.md").is_file())
        self.running.return_value = True
        agent.run(self.base, self.game, mode="verify", user_skill=self.user)
        self.assertEqual(self.prepare.call_count, 2)
        (self.core / "modmain.lua").write_text("independent edit")
        with self.assertRaisesRegex(RuntimeError, "内容不符"):
            agent.run(self.base, self.game, mode="verify")

    def test_no_changes_while_playing_or_not_logged_in(self):
        self.running.return_value = True
        with self.assertRaisesRegex(RuntimeError, "退出游戏"):
            agent.run(self.base, self.game)
        self.running.return_value = False
        self.login.return_value.returncode = 1
        with self.assertRaisesRegex(RuntimeError, "登录"):
            agent.run(self.base, self.game)
        self.prepare.assert_not_called()
        self.assertFalse(self.cfg.exists())
        self.assertFalse(self.core.exists())

    def test_conflicts_stop_before_writes(self):
        for target in [self.core / "scripts/jev_companion_config.lua", self.core / "modmain.lua",
                       self.user / "SKILL.md"]:
            with self.subTest(file=target):
                install.put(target, "local")
                with self.assertRaises(RuntimeError):
                    agent.run(self.base, self.game, user_skill=self.user)
                self.assertEqual(target.read_text(), "local")
                target.unlink()
        self.prepare.assert_not_called()
        self.assertFalse(self.cfg.exists())

    def test_updates_only_managed_files(self):
        private = self.base / package_mod.MOD / "scripts/jev_local_review_settings.lua"
        install.put(private, "local")
        agent.run(self.base, self.game)
        self.assertFalse((self.core / "scripts" / private.name).exists())
        src = self.base / ".agents" / agent.SKILL / "SKILL.md"
        target = self.core / agent.SKILL / "SKILL.md"
        install.put(src, src.read_bytes() + b"\nupdated")
        agent.run(self.base, self.game)
        self.assertEqual(target.read_bytes(), src.read_bytes())
        install.put(target, "locally modified")
        with self.assertRaisesRegex(RuntimeError, "本地修改"):
            agent.run(self.base, self.game)
        self.assertEqual(target.read_text(), "locally modified")

    def test_explicit_agy_no_codex_call_or_backend_switch(self):
        self.mock(agent.shutil, "which", return_value="agy.exe")
        agent.run(self.base, self.game, backend="agy")
        self.assertFalse(any("login" in call.args[0] for call in self.login.call_args_list))
        self.assertEqual(backend_for("buddy2", load_config(self.cfg))["type"], "agy")
        with self.assertRaisesRegex(RuntimeError, "其他模型"):
            agent.run(self.base, self.game, backend="codex")
