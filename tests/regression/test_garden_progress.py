import unittest
from copy import deepcopy

from team_capabilities.planning.garden_progress import garden_review
from team_capabilities.planning.solo_build import camp_facts


class GardenProgress(unittest.TestCase):
    def setUp(self):
        self.field = dict(fields=0, near_home=True, options=[], verified=[])
        self.a = dict(buddy=dict(prefab="wickerbottom", inventory={}),
                      places={"home": {"anchor_id": "building:121"}},
                      world=dict(day=1, phase="day", season="autumn"),
                      capabilities=["farm_plot"], farm=self.field)
        self.b = dict(buddy=dict(prefab="wendy", inventory={"seeds": 6}))

    def review(self, day=10):
        self.a["world"]["day"] = day
        return garden_review(self.a, self.b)

    def test_materials_are_not_field_and_shared_seeds_require_transfer(self):
        self.a["buddy"]["inventory"]["farm_plow_item"] = 1
        self.assertFalse(self.review(1)["到期未核实"])
        self.assertEqual(self.review(3)["到期未核实"], ["D2 备四粒种", "D3 耕地落成"])
        self.assertEqual(self.review(3)["队友另持未交接"]["seeds"], 6)
        self.field.update(fields=1, plants=3, verified={"sown": {"seeds": 3}})
        self.a["buddy"]["inventory"]["seeds"] = 1
        self.assertEqual(self.review(4)["到期未核实"], ["D4 播下四株"])

    def test_duo_report_does_not_give_away_actions(self):
        self.field.update(options=[dict(action="farm_birdcheck", id="birdcheck_532")])
        self.a["world"]["day"] = 8
        snapshot = deepcopy(self.a)
        a, b = [camp_facts(dict(observation=x), peer=y)["农耕验收"]
                for x, y in ((self.a, self.b), (self.b, self.a))]
        self.assertEqual(a["到期未核实"], b["到期未核实"])
        self.assertEqual(a["捕鸟育种可选"][0]["plot_id"], "birdcheck_532")
        self.assertNotIn("birdcheck_532", str(b))
        self.assertEqual(self.a, snapshot)

    def test_care_and_ripe_are_not_harvest(self):
        rec = dict(sown={"seeds": 4}, farm_tend=1, harvest=[])
        self.field.update(fields=1, plants=3, ripe=1, verified=rec,
                          tile=dict(nutrients=[0, 0, 2], demand=[0, 2, 2]))
        self.assertEqual(self.review(6)["照料缺口"]["养分缺口"], {"堆肥": 2})
        self.assertIn("D8 首收进包", self.review(8)["到期未核实"])
        rec["harvest"] = {"tomato": 1}
        self.assertIn("D6 照料与水肥复查", self.review(8)["到期未核实"])
        self.field["tile"]["nutrients"][1] = 3
        self.assertEqual(self.review(8)["到期未核实"], ["D8 捕鸟入笼"])

    def test_trap_feed_pickup_and_sowing_are_separate(self):
        rec = dict(sown={"seeds": 4}, farm_water=1, harvest={"asparagus": 1})
        self.field.update(fields=1, verified=rec, trap_state="sprung", bird_held=True, cage="empty")
        self.assertIn("D8 捕鸟入笼", self.review()["到期未核实"])
        self.field.update(cage="occupied", bird_drops={"asparagus_seeds": True})
        rec["farm_birdasparagus"] = 1
        self.assertEqual(len(self.review()["到期未核实"]), 2)
        self.a["buddy"]["inventory"]["asparagus_seeds"] = 1
        self.assertEqual(self.review()["到期未核实"], ["D10 番茄或芦笋复种"])
        self.a["buddy"]["inventory"].clear()
        rec["replanted"] = {"asparagus_seeds": 1}
        self.assertEqual(self.review()["到期未核实"], [])

    def test_field_edge_keeps_real_plot_without_inventing_a_cage(self):
        self.a["buddy"]["inventory"]["seeds"] = 4
        self.field.update(near_home=False, fields=1, options=[
            dict(action="farm_sow", seed="seeds", id="sow_119111_seeds")])
        plan = self.review(3)
        self.assertEqual(plan["田间建议"]["下一步"]["plot_id"], "sow_119111_seeds")
        self.assertIn("田边", plan["复查"])
        self.assertEqual(plan["鸟笼"], "待近营复查")
        self.field["options"] = []
        self.assertNotIn("田间建议", self.review(3))

    def test_same_day_care_while_away_never_overrules_fresh_problems(self):
        self.field.update(fields=1, plants=1, near_home=False,
                          verified=dict(sown={"seeds": 5}, farm_tend=11, care_day=6))
        self.assertEqual(self.review(6)["到期未核实"], [])
        self.assertIn("当天田检", self.review(6))
        self.assertIn("D6 照料与水肥复查", self.review(7)["到期未核实"])
        self.field.update(near_home=True, dry=1)
        self.assertIn("D6 照料与水肥复查", self.review(6)["到期未核实"])
        self.assertNotIn("当天田检", self.review(6))

    def test_missing_home_or_empty_lua_table(self):
        self.a.update(capabilities=[], farm=[], places=[])
        self.assertEqual(self.review()["地块"], "待核实")
        self.assertIn("D2 确认营地", self.review()["到期未核实"])
        self.assertIn("set_home", self.review()["复查"])
        self.assertFalse(garden_review(self.b))

    def test_existing_variety_breeding_tracks_stay_visible_alongside_stinger_track(self):
        rec = dict(
            sown={"seeds": 4, "potato_seeds": 1, "garlic_seeds": 2},
            specialty_sown={"potato_seeds": 1, "garlic_seeds": 2},
            harvest={"potato": 1, "pumpkin": 1},
            replanted={"potato_seeds": 1},
            farm_tend=7,
            farm_water=1,
            restored_from_save=True,
        )
        self.a["buddy"]["inventory"].update(potato_seeds=1, pumpkin_seeds=1)
        self.field.update(
            fields=1,
            plants=4,
            near_home=True,
            verified=rec,
            tile=dict(
                counts=dict(potato=1, pumpkin=1, garlic=2),
                family=dict(potato=1, pumpkin=1, garlic=2),
                nutrients=[20, 20, 20],
                demand=[4, 4, 4],
            ),
        )
        out = self.review(10)
        tracks = out["品种路线验收"]
        self.assertEqual(tracks["首收已核实"], {"potato": 1, "pumpkin": 1})
        self.assertIn("potato", tracks["已有品种留种"])
        self.assertIn("pumpkin", tracks["已有品种留种"])
        self.assertIn("potato", tracks["已有品种复种"])
        self.assertIn("garlic", tracks["已有品种复种"])
        self.assertIn("potato", tracks["同种扩种"]["多株扩繁(>=2)"])
        self.assertIn("garlic", tracks["同种扩种"]["多株扩繁(>=2)"])
        self.assertIn("奶油土豆泥", tracks["同种扩种"]["土豆泥路线"])
        self.assertFalse(tracks["番茄或芦笋专项"]["定向留种"])
        self.assertIn("无鸟笼时照常", tracks["无鸟笼留种说明"])
        self.assertEqual(out["证据区分"]["存档边界"], "已沿用同世界同营地存档实绩")

    def test_away_from_field_preserves_history_and_separates_pending_rechecks(self):
        rec = dict(
            sown={"seeds": 2},
            harvest={"potato": 1},
            specialty_sown={"potato_seeds": 1},
            farm_tend=5,
            last_seen_day=8,
            last_seen_fields=1,
            last_seen_plants=4,
            last_seen_counts=dict(potato=1, pumpkin=1, garlic=2),
            restored_from_save=True,
        )
        self.field.update(fields=1, plants=0, near_home=False, options=[], verified=rec)
        out = self.review(10)
        self.assertNotIn("D2 备四粒种", out["到期未核实"])
        self.assertNotIn("D4 播下四株", out["到期未核实"])
        self.assertNotIn("D8 首收进包", out["到期未核实"])
        ev = out["证据区分"]
        self.assertIn("离田不可见", ev["当前可见性"])
        self.assertEqual(ev["当前田边眼前缺口"], "离田未见，返营后复查")
        self.assertTrue(any("已核实首播>=4株" in x for x in ev["同存档已核实实绩"]))
        self.assertTrue(any("当前离田" in x for x in ev["离田或重载待复查项"]))
        self.assertIn("仅1株/1粒土豆", out["品种路线验收"]["同种扩种"]["土豆泥路线"])
