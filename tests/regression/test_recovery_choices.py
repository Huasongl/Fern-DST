from copy import deepcopy
from pathlib import Path
import unittest

from team_capabilities.planning.field_value import personal_options


class SharedRecovery(unittest.TestCase):
    def row(self, name="wilson"):
        return {"observation": dict(bound=True, buddy=dict(prefab=name, health=93, health_max=150,
            health_cap=100, hunger=20, hunger_max=150, sanity=45, sanity_max=200,
            inventory=dict(meatballs=1, healingsalve=1)), world=dict(day=12, phase="night",
            seconds_until_next_phase=90), foods=[dict(prefab="meatballs", count=1,
            health_delta=3, sanity_delta=5, hunger_delta=62.5)],
            healers=[dict(prefab="healingsalve", count=1, health_delta=20)])}

    def test_reservations_apply_to_health_sanity_and_hunger_together(self):
        for name in ("wendy", "wilson", "wickerbottom", "wathgrithr"):
            row = self.row(name)
            row["current_task_board"] = {"tasks": [dict(status="ready", target=dict(
                type="give_buddy", prefab="meatballs", count=1))]}
            before = deepcopy(row)
            out = personal_options(row, "buddy2")
            self.assertEqual(row, before)
            self.assertEqual(out["按基础消耗空腹前秒数"], 128)
            self.assertEqual(out["下一餐缺口"]["补足一昼夜还需"], 55)
            self.assertNotIn("未预留即食", out["理智收支参考"])
            self.assertNotIn("可选单份实补生命及理智变化", out["回血参考"])
            self.assertEqual(out["回血参考"]["随身治疗单份实补"], {"healingsalve": 7})
            row["current_task_board"]["tasks"][0]["status"] = "cancelled"
            out = personal_options(row, "buddy2")
            self.assertNotIn("下一餐缺口", out)
            self.assertEqual(out["回血参考"]["可选单份实补生命及理智变化"]["meatballs"], [3, 5])

    def test_budget_distinguishes_unserved_dinner_and_empty_return(self):
        row = self.row("wendy")
        obs = row["observation"]
        obs["buddy"].update(position=dict(x=135, z=0), hunger=8.4,
                            inventory=dict(berries=3, monstermeat=1))
        obs["foods"] = [dict(prefab="berries", count=3, hunger_delta=9.375, sanity_delta=0, health_delta=0)]
        obs["places"] = dict(home=dict(x=0, z=0))
        row["current_task_board"] = {"tasks": [dict(status="ready", target=dict(
            type="cook_meal", ingredients=["monstermeat", "berries", "berries", "berries"]))]}
        info = personal_options(row, "buddy1")
        self.assertEqual(info["可直接吃的安全库存折合饱食"], 0)
        self.assertLess(info["下一餐缺口"]["直返加20秒备餐后距断粮秒"], 0)
        self.assertIn("就地选择", info["下一餐缺口"])

    def test_dusk_forecast_and_chest_not_equipment(self):
        r = self.row()
        o = r["observation"]
        o["buddy"].update(sanity=65, inventory={"footballhat": 1, "axe": 1})
        o.update(world=dict(phase="dusk", seconds_until_next_phase=180, phase_duration_seconds={"night": 90}),
                 containers=[dict(prefab="treasurechest", guid=15, contents_known=True,
                                  items=[dict(prefab="spear", count=1)])],
                 equipment=[dict(prefab="footballhat", equipped=True, usable=True, armor_percent=.22)])
        out = personal_options(r, "buddy1")
        self.assertEqual(out["理智收支参考"]["仅计基础消耗至天亮百分比"], 21.2)
        self.assertIn("缺合格", out["理智收支参考"]["影怪"])
        self.assertEqual(out["备用战具"]["公箱候选需取出验耐久"], {"15": ["spear"]})
        self.assertEqual(out["备用战具"]["个人缺口"], ["武器", "头盔"])
        o["containers"][0]["contents_known"] = False
        o["equipment"][0]["armor_percent"] = .9
        o["equipment"].append(dict(prefab="spear", equipped=True, usable=True, damage=34))
        out = personal_options(r, "buddy1")
        self.assertNotIn("公箱候选需取出验耐久", out["备用战具"])
        self.assertNotIn("个人缺口", out["备用战具"])
        self.assertIn("击杀", out["理智收支参考"]["影怪"])

    def test_missing_food_snapshot_does_not_mean_empty(self):
        r = self.row("wathgrithr")
        del r["observation"]["foods"]
        out = personal_options(r, "buddy1")
        self.assertNotIn("下一餐缺口", out)
        self.assertIn("战斗", out["理智收支参考"]["恢复途径"])
        self.assertEqual(out["备用战具"]["再做战盔缺料"], dict(rocks=2, goldnugget=2))

    def test_tentacle_pickup_and_receipt(self):
        try:
            from lupa.lua51 import LuaRuntime
        except ImportError:
            self.skipTest("Requires Lua 5.1")
        LuaRuntime().execute(Path("tests/regression/tentacle_pickup.lua").read_text(encoding="utf8"))
