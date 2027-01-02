from pathlib import Path
import unittest

from team_capabilities.planning.wickerbottom_outlook import combat_review

try:
    from lupa.lua51 import LuaRuntime
except ImportError:
    LuaRuntime = None


class WickerCombat(unittest.TestCase):
    @unittest.skipIf(LuaRuntime is None, "Lua 5.1 needed")
    def test_shared_spider_exit(self):
        LuaRuntime().execute(Path("tests/regression/spider_exit.lua").read_text(encoding="utf8"))

    @unittest.skipIf(LuaRuntime is None, "Lua 5.1 needed")
    def test_shadow_and_clockwork_escape_bearings(self):
        lua = LuaRuntime()
        lua.execute('package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path')
        lua.execute(Path("tests/regression/clockwork_escape.lua").read_text(encoding="utf8"))

    @unittest.skipIf(LuaRuntime is None, "Lua 5.1 needed")
    def test_herd_and_intercept(self):
        LuaRuntime().execute(Path("tests/regression/wicker_hounds.lua").read_text(encoding="utf8"))

    def test_actual_hits_and_recovery(self):
        obs = dict(buddy=dict(health=90, health_max=125),
                   enemies=[dict(prefab="hound", health=150, targeting_buddy=True)],
                   foods=[dict(prefab="butter", health_delta=40), dict(prefab="rot", health_delta=-1)],
                   equipment=[dict(prefab="footballhat", armor_percent=.28),
                              dict(prefab="hambat", damage=59.5)])
        review = combat_review(obs)
        self.assertEqual(review["缺失生命"], 35)
        self.assertTrue(review["备帽提示"])
        self.assertEqual(len(review["回血食物"]), 1)
        self.assertEqual(review["猎犬"][0]["按面板估计命中次数"], 3)
        obs["equipment"][1]["damage"] = 40
        self.assertEqual(combat_review(obs)["猎犬"][0]["按面板估计命中次数"], 4)
