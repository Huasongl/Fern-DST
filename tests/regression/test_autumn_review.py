import unittest

from team_capabilities.planning.solo_build import camp_facts
from team_capabilities.planning.autumn_review import field_grid, loot_check
from team_capabilities.planning.wickerbottom_outlook import combat_review, return_safety


class AutumnReview(unittest.TestCase):
    def test_countdown_and_overlap(self):
        obs = dict(world=dict(phase="night", seconds_until_next_phase=105),
                   buddy=dict(in_light=True),
                   equipment=[dict(prefab="torch", equipped=True, burn_seconds=72, fuel_percent=.96),
                              dict(prefab="torch", burn_seconds=15, fuel_percent=.21)],
                   refueling=dict(targets=[dict(lit=True, distance=2, burn_seconds=45)]))
        result = return_safety(obs)
        self.assertEqual(105, result["当前相位剩余秒"])
        self.assertEqual(28, result["照明秒数估算"]["含换装余量缺秒"])
        self.assertTrue(result["照明防耗尽预警"])
        obs["equipment"].append(dict(prefab="torch", burn_seconds=75, fuel_percent=1))
        self.assertFalse(return_safety(obs)["照明防耗尽预警"])
        obs["buddy"]["in_light"] = False
        self.assertTrue(return_safety(obs)["照明防耗尽预警"])

    def test_winter_reserve_and_unfinished_meal(self):
        obs = dict(buddy=dict(prefab="wickerbottom", hunger=35, inventory=dict(bonestew=1, seeds=10)),
                   world=dict(phase="night", seconds_until_next_phase=54),
                   foods=[dict(prefab="bonestew", count=1, hunger_delta=150, sanity_delta=5, health_delta=12)],
                   camp_work=dict(fixtures=[dict(prefab="cookpot", product="meatballs", phase="cooking")]))
        result = camp_facts(dict(observation=obs))["秋末复查"]
        self.assertEqual(40, result["当餐补到75另留150至少缺"])
        self.assertEqual(0, result["留150后当餐可用"])
        self.assertEqual("cooking", result["锅内另核"][0]["phase"])
        self.assertIn("仍可补救", result["阶段"])
        obs["world"]["phase"] = "day"
        self.assertNotIn("夜间初检", camp_facts(dict(observation=obs))["秋末复查"]["阶段"])

    def test_isolation_and_spare(self):
        obs = dict(enemies=[dict(prefab="knight", hostile=True, x=x, z=4, targeting_buddy=True)
                            for x in [3, 10]],
                   equipment=[dict(prefab="footballhat", guid=2, armor_percent=.09, equipped=True),
                              dict(prefab="footballhat", guid=3, armor_percent=.96)])
        check = combat_review(obs)["接战复查"]
        self.assertEqual(2, check["同时锁定"])
        self.assertEqual(1, check["可见目标"][0]["周边12单位其他威胁"])
        self.assertEqual(3, check["最好备用盔"]["guid"])
        self.assertTrue(check["检查退路"])

    def test_seen_does_not_mean_picked(self):
        obs = dict(buddy=dict(inventory=dict(meat=1)), nearby=[dict(kind="pickup", product="meat", guid=6)])
        row = dict(role_history=[dict(inventory=dict(meat=1))], observation=obs)
        self.assertFalse(loot_check(row)["较上次背包净变化"])
        obs["nearby"] = []
        self.assertFalse(loot_check(row)["较上次背包净变化"])
        obs["buddy"]["inventory"]["meat"] = 5
        self.assertEqual(4, loot_check(row)["较上次背包净变化"]["meat"])

    def test_partial_plot(self):
        farm = dict(field_view="partial", verified=dict(last_plots=[
            dict(day=17, cells=["1:potato:growing", "3:farm_soil", "9:farm_soil_debris"],
                 dry_cells=[1], clear_cells=[9])]))
        check = field_grid(farm)[0]
        self.assertTrue(check["需到场复查"])
        self.assertEqual([1], check["缺水"])
        self.assertEqual([9], check["待辨认清理"])
        self.assertEqual([3], check["已有土堆"])
        self.assertEqual([2, 4, 5, 6, 7, 8], check["未见占位"])
