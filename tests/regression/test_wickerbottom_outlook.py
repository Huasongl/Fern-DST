"""Regression scenarios for Wickerbottom's duo/solo planning and survival outlook."""
import json
import unittest
from pathlib import Path

from team_capabilities.planning.solo_build import solo_guide
from team_capabilities.planning.wickerbottom_outlook import (
    farm_status,
    food_and_sharing,
    outlook,
    return_safety,
    sanity_check,
    warmth_and_winter,
)


def recipe(known=False, can_prototype=True, **needs):
    return dict(
        supported=True,
        known=known,
        can_prototype=can_prototype,
        ingredients=[dict(prefab=p, count=n) for p, n in needs.items()],
    )


class WickerbottomOutlookTests(unittest.TestCase):
    def test_wickerbottom_guide_fits_window_and_covers_core_lessons(self):
        guide = solo_guide(Path(".agents/skills/play-dst"), "wickerbottom")
        self.assertLessEqual(len(guide), 6000)
        for phrase in (
            "薇克巴顿",
            "二本",
            "立即可食鲜粮",
            "harvest_meal",
            "wateringcan",
            "farm_weed",
            "book_horticulture",
            "green_cap_cooked",
            "blue_cap_cooked",
            "statueglommer",
            "glommerflower",
            "glommerfuel",
            "earmuffshat",
            "winterhat",
            "beefalohat",
            "bishop",
            "knight",
            "rook",
            "非必要采集",
        ):
            self.assertIn(phrase, guide)

    def test_sanity_check_separates_science2_prototypes_and_glommer_full_moon(self):
        obs = dict(
            world=dict(season="autumn", phase="night", moonphase="full", isfullmoon=True),
            buddy=dict(prefab="wickerbottom", sanity=72.4, sanity_max=250, inventory=dict(glommerfuel=1)),
            library=dict(
                books=[dict(prefab="book_horticulture", uses=4)],
                garden=dict(candidates=5, fields=2, berries=3),
                fresh_caps=dict(green_cap=2),
            ),
            foods=[
                dict(prefab="meatballs", count=1, freshness="fresh", hunger_delta=62.5, sanity_delta=5, health_delta=3),
                dict(prefab="berries", count=2, freshness="stale", hunger_delta=3.1, sanity_delta=0, health_delta=0),
            ],
            recipes=dict(
                # Science-1 free recipes must NEVER appear as +15 sanity prototype candidates
                spear=recipe(known=False, can_prototype=True, twigs=2, rope=1, flint=1),
                wateringcan=recipe(known=False, can_prototype=True, boards=2, rope=1),
                winterhat=recipe(known=False, can_prototype=True, beefalowool=4, silk=4),
                # Science-2 recipes: unknown + can_prototype should appear; already known should not
                footballhat=recipe(known=False, can_prototype=True, pigskin=1, rope=1),
                birdcage=recipe(known=False, can_prototype=True, papyrus=2, goldnugget=6, seeds=2),
                heatrock=recipe(known=True, can_prototype=False, rocks=10, pickaxe=1, flint=3),
            ),
            perception=dict(pois=[dict(prefab="statueglommer", guid=501, x=-120, z=88, distance=6.5)]),
            nearby=[dict(guid=501, prefab="statueglommer", product="glommerflower", kind="pick", distance=6.5, x=-120, z=88)],
        )
        res = sanity_check(obs)
        self.assertEqual(res["状态"], "告急")
        self.assertTrue(res["需优先恢复"])
        self.assertEqual(res["二本原型回理智候选"], ["birdcage", "footballhat"])
        self.assertEqual(res["新鲜待烤蘑菇"], {"green_cap": 2})
        self.assertEqual(res["新鲜正向理智食物"][0]["prefab"], "meatballs")
        self.assertTrue(res["格罗姆"]["满月"])
        self.assertEqual(res["格罗姆"]["雕像线索"]["guid"], 501)
        self.assertEqual(res["格罗姆"]["随身花与黏液"], {"glommerfuel": 1})
        self.assertEqual(res["格罗姆"]["附近可见花或黏液"][0]["product"], "glommerflower")
        # 72.4 - 33 = 39.4 <= 62.5 (25% of 250) -> book is NOT above_floor
        self.assertFalse(res["随身园艺书"][0]["above_floor"])

        obs["buddy"]["sanity"] = 45.0
        self.assertEqual(sanity_check(obs)["状态"], "影怪风险")
        obs["buddy"]["sanity"] = 160.0
        self.assertEqual(sanity_check(obs)["状态"], "正常")
        self.assertTrue(sanity_check(obs)["随身园艺书"][0]["above_floor"])

    def test_food_and_sharing_flags_rations_fire_eat_ready_pot_and_peer(self):
        obs = dict(
            buddy=dict(prefab="wickerbottom", health=95, hunger=42, inventory=dict(froglegs=4, berries=1)),
            foods=[
                dict(prefab="berries", count=1, freshness="fresh", hunger_delta=9.4, health_delta=0, sanity_delta=0),
                dict(prefab="froglegs", count=2, freshness="stale", hunger_delta=4.0, health_delta=0, sanity_delta=-10),
            ],
            refueling=dict(targets=[dict(building_id="building:10", prefab="firepit", lit=True, fuel_percent=0.8, distance=2.1)]),
            camp_work=dict(fixtures=[dict(building_id="building:20", prefab="cookpot", phase="ready", product="meatballs")]),
        )
        peer = dict(buddy=dict(prefab="wendy", health=150, hunger=125, inventory=dict(froglegs=9, meatballs=1)))
        res = food_and_sharing(obs, peer=peer)
        self.assertTrue(res["缺随身应急粮"])
        self.assertEqual(res["应急鲜粮份数"], 1)
        self.assertTrue(res["火边可直接独立eat"])
        self.assertEqual(res["待取熟锅（单下harvest_meal）"][0]["product"], "meatballs")
        self.assertEqual(res["队友分食参考"]["队友随身肉与熟菜"]["froglegs"], 9)

    def test_warmth_and_winter_checks_stone_durability_pickaxe_and_baskets(self):
        obs = dict(
            buddy=dict(
                prefab="wickerbottom",
                inventory=dict(rocks=7, flint=3, pickaxe=1, silk=4, beefalowool=2, boards=2, rope=1, rabbit=1, twigs=1),
            ),
            equipment=[dict(prefab="pickaxe", guid=77, equipped=True, usable=True)],
            thermal=dict(winter_insulation=0, stones=[dict(guid=12, durability=0.13, temp=42.0)]),
            recipes=dict(
                earmuffshat=recipe(rabbit=2, twigs=1),
                winterhat=recipe(beefalowool=4, silk=4),
                beefalohat=recipe(beefalowool=8, horn=1),
                heatrock=recipe(rocks=10, pickaxe=1, flint=3),
                wateringcan=recipe(boards=2, rope=1),
                icebox=recipe(goldnugget=2, gears=1, cutstone=1),
                cutstone=recipe(rocks=3),
            ),
        )
        res = warmth_and_winter(obs)
        self.assertFalse(res["已有保暖头饰"])
        self.assertEqual(len(res["暖石低耐久预警"]), 1)
        self.assertTrue(res["手持镐阻塞暖石制作"])
        self.assertEqual(res["手持镐编号"], 77)
        baskets = res["各方案按随身单独试算"]
        self.assertEqual(baskets["兔耳罩兜底"]["还缺"], {"rabbit": 1})
        self.assertEqual(baskets["冬帽"]["还缺"], {"beefalowool": 2})
        self.assertEqual(baskets["牛角帽"]["还缺"], {"beefalowool": 6, "horn": 1})
        self.assertEqual(baskets["另做暖石"]["还缺"], {"rocks": 3})
        self.assertEqual(baskets["浇水壶"]["还缺"], {})
        self.assertEqual(baskets["针线包"], {"配方未确认": ["sewing_kit"]})
        self.assertEqual(baskets["冰箱"]["还缺"], {"goldnugget": 2, "gears": 1})

    def test_return_safety_detects_non_essential_gather_blocking_return_or_eat(self):
        obs = dict(
            world=dict(season="autumn", phase="dusk", remaining_seconds_in_phase=55),
            buddy=dict(prefab="wickerbottom", health=58, hunger=38, position=dict(x=210, z=210)),
            places=dict(home=dict(x=128, z=205)),
            equipment=[dict(prefab="torch", guid=5, usable=True, fuel_percent=0.18)],
            enemies=[dict(prefab="spiderqueen", guid=900, distance=14, targeting_buddy=False, x=200, z=200)],
        )
        board = dict(
            tasks=[
                dict(id="pick_berries", status="running", target=dict(type="inventory", prefab="berries", count=3)),
                dict(id="done_logs", status="done", target=dict(type="inventory", prefab="log", count=4)),
                dict(id="go_home", status="pending", depends_on=["pick_berries", "done_logs"], target=dict(type="move_to", x=128, z=205)),
                dict(id="eat_meat", status="pending", depends_on=["pick_berries"], target=dict(type="eat", prefab="froglegs", count=2)),
            ]
        )
        res = return_safety(obs, board)
        self.assertGreater(res["距营地"], 80)
        for pressure in ("夜近且距营地远", "照明余量不足", "低饱食需尽快进食", "低生命需避战回营"):
            self.assertIn(pressure, res["返营压力"])
        blocked = res["非必要采集阻塞返营或进食"]
        self.assertEqual(len(blocked), 2)
        self.assertEqual({b["受阻任务"] for b in blocked}, {"go_home", "eat_meat"})
        self.assertEqual({b["非必要前置"] for b in blocked}, {"pick_berries"})

    def test_farm_status_and_full_outlook_are_pure_and_non_mutating(self):
        obs = dict(
            world=dict(season="autumn", remaining_days_in_season=4, phase="day", moonphase="new", isfullmoon=False),
            buddy=dict(prefab="wickerbottom", health=125, hunger=90, sanity=180, sanity_max=250, inventory=dict(wateringcan=1)),
            farm=dict(
                near_home=True,
                fields=1,
                plants=6,
                dry=2,
                untended=3,
                weeds_or_rot=2,
                need_shovel=True,
                need_water_refill=True,
                demand=[0, 10, 2],
                cage="occupied",
                options=[dict(id="weed_41", action="farm_weed")],
            ),
        )
        board = dict(tasks=[], world_map=dict(field_notes=[dict(prefab="statueglommer", x=280, z=165, day=5)]))
        peer = dict(buddy=dict(prefab="wendy", health=150, hunger=110, inventory=dict(froglegs=6)))
        before = json.dumps([obs, board, peer], sort_keys=True)

        snap = outlook(obs, board=board, peer=peer)
        after = json.dumps([obs, board, peer], sort_keys=True)
        self.assertEqual(before, after)

        self.assertEqual(snap["农田与园艺"]["weeds_or_rot"], 2)
        self.assertTrue(snap["农田与园艺"]["need_shovel"])
        self.assertEqual(snap["农田与园艺"]["可执行田间选项"][0]["id"], "weed_41")
        self.assertEqual(snap["理智维护"]["格罗姆"]["雕像线索"]["x"], 280)
        self.assertEqual(snap["保暖与过冬"]["各方案按随身单独试算"]["浇水壶"], {"已有": True})
        self.assertEqual(farm_status(obs)["cage"], "occupied")


if __name__ == "__main__":
    unittest.main()
