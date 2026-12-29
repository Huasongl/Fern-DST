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
    def test_solo_host_and_woodland(self):
        try:
            from lupa.lua51 import LuaRuntime
        except ImportError:
            self.skipTest("requires Lua 5.1")
        LuaRuntime(unpack_returned_tuples=True).execute("dofile('tests/regression/solo_host.lua')")

    def test_solo_reading_budget_and_charcoal(self):
        from team_capabilities.planning.solo_build import camp_facts
        obs = dict(buddy=dict(prefab="wickerbottom", sanity=190, inventory=dict(charcoal=2, berries=3)),
                   recipes=dict(bookstation=recipe(papyrus=4), birdtrap=recipe(twigs=3),
                                cookpot=recipe(charcoal=6, cutstone=3, twigs=6)),
                   camp_work=dict(available=True, trees=[dict(status="burnt"),dict(status="unsafe",unsafe_reason="near_fire")]),
                   foods=[dict(prefab="vegstinger", sanity_delta=33, freshness="fresh", container_guid=4, count=1),
                          dict(prefab="meatballs", sanity_delta=5, freshness="fresh", count=1)])
        facts = camp_facts(dict(observation=obs))
        self.assertEqual(facts["制炭复查"]["按随身首锅缺炭"], 4)
        self.assertEqual(facts["制炭复查"]["眼前树况"], {"burnt":1, "near_fire":1})
        self.assertEqual(facts["出门核对"]["分食与口粮"]["一份肉丸配菜还缺"], 0)
        check = facts["出门核对"]["理智维护"]
        self.assertEqual(check["二本原型回理智候选"], [])
        self.assertEqual(check["园艺量产复查"]["抵消一次园艺书尚缺理智"], 28)
        obs["foods"][0].pop("container_guid")
        obs["structures"]=[dict(prefab="cookpot")]
        self.assertNotIn("按随身首锅缺炭",camp_facts(dict(observation=obs))["制炭复查"])
        self.assertEqual(sanity_check(obs)["园艺量产复查"]["抵消一次园艺书尚缺理智"], 0)

    def test_wickerbottom_guide_fits_window_and_covers_core_lessons(self):
        guide = solo_guide(Path(".agents/skills/play-dst"), "wickerbottom")
        self.assertLessEqual(len(guide), 6000)
        for phrase in (
            "我不能睡觉",
            "薇克巴顿",
            "二本",
            "照明防耗尽红线",
            "新鲜配菜",
            "vegstinger",
            "trailmix",
            "frogglebunwich",
            "立即可食鲜粮",
            "harvest_meal",
            "wateringcan",
            "farm_plow_item",
            "farm_hoe",
            "hoe_equipped",
            "empty_mounds",
            "farm_split",
            "farm_fill",
            "farm_weed",
            "birdcage",
            "birdtrap",
            "trial_only",
            "book_horticulture",
            "农耕验收",
            "D2 备种",
            "D3 开田",
            "D4 首播 4 株",
            "D6 前养护",
            "D8 首收+备笼捕鸟",
            "D10 定向留种复种",
            "bookstation",
            "green_cap_cooked",
            "blue_cap_cooked",
            "blue_mushroom",
            "open_phase",
            "depleted",
            "harvestable",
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

    def test_sanity_check_separates_science2_prototypes_bookstation_and_glommer_full_moon(self):
        obs = dict(
            world=dict(season="autumn", phase="night", moonphase="full", isfullmoon=True),
            buddy=dict(prefab="wickerbottom", sanity=72.4, sanity_max=250, inventory=dict(glommerfuel=1)),
            library=dict(
                books=[dict(prefab="book_horticulture", uses=1)],
                garden=dict(candidates=5, fields=2, berries=3),
                fresh_caps=dict(green_cap=2),
            ),
            places=dict(buildings=[dict(id="building:99", prefab="bookstation", status="observed")]),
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
        self.assertTrue(res["书架已建"])
        self.assertEqual(res["低耐久需书架修补"], ["book_horticulture"])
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

    def test_food_and_sharing_tracks_side_dishes_low_hunger_trap_and_dish_cues(self):
        obs = dict(
            buddy=dict(
                prefab="wickerbottom",
                health=65,
                hunger=18,
                inventory=dict(froglegs=2, berries=3, carrot=1, acorn=1, twigs=2, ice=2),
            ),
            foods=[
                dict(prefab="berries", count=3, freshness="fresh", hunger_delta=9.4, health_delta=0, sanity_delta=0),
                dict(prefab="carrot", count=1, freshness="fresh", hunger_delta=12.5, health_delta=1, sanity_delta=0),
                dict(prefab="froglegs", count=2, freshness="stale", hunger_delta=4.0, health_delta=0, sanity_delta=-10),
            ],
            refueling=dict(targets=[dict(building_id="building:10", prefab="firepit", lit=True, fuel_percent=0.8, distance=2.1)]),
            camp_work=dict(fixtures=[dict(building_id="building:20", prefab="cookpot", phase="ready", product="meatballs")]),
        )
        peer = dict(buddy=dict(prefab="wendy", health=150, hunger=125, inventory=dict(froglegs=9, meatballs=1)))
        res = food_and_sharing(obs, peer=peer)
        self.assertFalse(res["缺随身应急粮"])
        self.assertEqual(res["应急鲜粮份数"], 4)
        # Side dishes: 3 berries + 1 carrot + 1 acorn + 2 ice = 7 >= 6 (enough for 2 pot meals!)
        self.assertEqual(res["配菜总数"], 7)
        self.assertFalse(res["缺双人配菜"])
        # Hunger 18 < 25 triggers low-hunger berry-loop warning
        self.assertTrue(res["低饱食防大额生采"])
        self.assertTrue(res["挑食变质警告"])
        self.assertTrue(any("trailmix" in c for c in res["可做锅菜线索"]))
        self.assertTrue(any("frogglebunwich" in c for c in res["可做锅菜线索"]))
        self.assertTrue(res["火边可直接独立eat"])
        self.assertEqual(res["待取熟锅（单下harvest_meal）"][0]["product"], "meatballs")
        self.assertEqual(res["队友分食参考"]["队友随身肉与熟菜"]["froglegs"], 9)

        # Low side-dish inventory (< 6) triggers shortage warning
        obs_low = dict(
            buddy=dict(prefab="wickerbottom", health=100, hunger=80, inventory=dict(berries=2)),
            foods=[dict(prefab="berries", count=2, freshness="fresh", hunger_delta=9.4, health_delta=0, sanity_delta=0)],
        )
        res_low = food_and_sharing(obs_low)
        self.assertTrue(res_low["缺双人配菜"])
        self.assertFalse(res_low["低饱食防大额生采"])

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
                bookstation=recipe(boards=4, papyrus=2, livinglog=2),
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
        self.assertEqual(baskets["书架"]["还缺"]["livinglog"], 2)

    def test_return_safety_detects_non_essential_and_eat_blocking_return_and_lighting_guards(self):
        obs = dict(
            world=dict(season="autumn", phase="dusk", remaining_seconds_in_phase=55),
            buddy=dict(
                prefab="wickerbottom",
                health=58,
                hunger=38,
                position=dict(x=210, z=210),
                inventory=dict(twigs=6, cutgrass=1),
            ),
            places=dict(home=dict(x=128, z=205)),
            equipment=[dict(prefab="torch", guid=5, usable=True, fuel_percent=0.41)],
            enemies=[dict(prefab="spiderqueen", guid=900, distance=14, targeting_buddy=False, x=200, z=200)],
        )
        board = dict(
            tasks=[
                dict(id="pick_berries", status="running", target=dict(type="inventory", prefab="berries", count=3)),
                dict(id="eat_raw", status="blocked", target=dict(type="eat", prefab="smallmeat", count=1)),
                dict(id="done_logs", status="done", target=dict(type="inventory", prefab="log", count=4)),
                dict(id="go_home", status="pending", depends_on=["pick_berries", "done_logs"], target=dict(type="move_to", x=128, z=205)),
                dict(id="visit_pot", status="pending", depends_on=["eat_raw"], target=dict(type="visit_building", building_id="building:100930")),
                dict(id="eat_meat", status="pending", depends_on=["pick_berries"], target=dict(type="eat", prefab="froglegs", count=2)),
            ]
        )
        res = return_safety(obs, board)
        self.assertGreater(res["距营地"], 80)
        self.assertFalse(res["可合备用火把(2枝2草)"])
        self.assertTrue(res["照明防耗尽预警"])
        # 6 twigs + 41% torch -> building cookpot (6 twigs) would drop twigs to 0!
        self.assertTrue(res["建锅留枝预警"])
        for pressure in (
            "夜近且距营地远",
            "火把低于70%且缺备用2枝2草",
            "建锅将耗光备用火把树枝(需先凑8枝或先合火把)",
            "低饱食需尽快进食",
            "低生命需避战回营",
        ):
            self.assertIn(pressure, res["返营压力"])
        blocked = res["非必要采集阻塞返营或进食"]
        self.assertEqual(len(blocked), 3)
        self.assertEqual({b["受阻任务"] for b in blocked}, {"go_home", "visit_pot", "eat_meat"})
        self.assertIn("eat:smallmeat", {b["前置采集物"] for b in blocked})

        # With >=8 twigs and >=2 grass (or torch >= 70%), lighting & cookpot warnings clear
        obs_safe = dict(obs, buddy=dict(obs["buddy"], inventory=dict(twigs=8, cutgrass=3)))
        res_safe = return_safety(obs_safe, {})
        self.assertTrue(res_safe["可合备用火把(2枝2草)"])
        self.assertFalse(res_safe["照明防耗尽预警"])
        self.assertFalse(res_safe["建锅留枝预警"])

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

    def test_blue_mushroom_revisit_raw_vs_cooked_and_vegstinger_cues(self):
        obs = dict(
            world=dict(season="autumn", phase="night", moonphase="new", isfullmoon=False),
            buddy=dict(
                prefab="wickerbottom",
                health=95,
                hunger=65,
                sanity=88,
                sanity_max=250,
                inventory=dict(asparagus=1, ice=1, carrot=1, blue_cap=1),
            ),
            library=dict(books=[], fresh_caps=dict(blue_cap=1)),
            pois=[dict(guid=701, prefab="blue_mushroom", x=10, z=20, distance=5.2, harvestable=True)],
            foods=[
                dict(prefab="asparagus", count=1, freshness="fresh", hunger_delta=12.5, health_delta=3, sanity_delta=0),
                dict(prefab="carrot", count=1, freshness="fresh", hunger_delta=12.5, health_delta=1, sanity_delta=0),
                dict(prefab="blue_cap", count=1, freshness="fresh", hunger_delta=12.5, health_delta=20, sanity_delta=-15),
            ],
        )
        board = dict(
            world_map=dict(
                field_notes=[
                    dict(prefab="blue_mushroom", x=10, z=20, seen_day=4, open_phase="night"),
                    dict(prefab="blue_mushroom", x=30, z=40, seen_day=3, open_phase="night", depleted=True),
                    dict(prefab="green_mushroom", x=-15, z=12, seen_day=5, open_phase="dusk"),
                ]
            )
        )
        san = sanity_check(obs, board)
        self.assertIn("blue_cap_cooked", san["蓝蘑菇生熟提示"])
        self.assertIn("已在foods", san["蓝蘑菇生熟提示"])
        obs_no_raw = dict(obs, foods=[row for row in obs["foods"] if row["prefab"] != "blue_cap"])
        self.assertIn("未列在foods", sanity_check(obs_no_raw, board)["蓝蘑菇生熟提示"])
        self.assertEqual(san["现场菇点"][0]["harvestable"], True)
        revisits = san["菇点回访（上次目击，采前复查）"]
        self.assertEqual(len(revisits), 3)
        self.assertTrue(revisits[0]["本相位开放"])
        self.assertFalse(revisits[1]["本相位开放"])  # depleted=True
        self.assertFalse(revisits[2]["本相位开放"])  # dusk != night

        food = food_and_sharing(obs)
        # asparagus(1.0) + carrot(1.0) + blue_cap(0.5) = 2.5 > 2.0 + ice(1) -> vegstinger!
        self.assertTrue(any("vegstinger" in c for c in food["可做锅菜线索"]))

        # Without ice, vegstinger must NOT be suggested
        obs_no_ice = dict(obs, buddy=dict(obs["buddy"], inventory=dict(asparagus=1, carrot=1, blue_cap=1)))
        self.assertFalse(any("vegstinger" in c for c in food_and_sharing(obs_no_ice)["可做锅菜线索"]))

    def test_farm_status_reads_live_tile_tools_seeds_and_blockers(self):
        obs = dict(
            world=dict(season="autumn", remaining_days_in_season=6, phase="day"),
            buddy=dict(
                prefab="wickerbottom",
                inventory=dict(
                    farm_hoe=1,
                    seeds=3,
                    tomato_seeds=4,
                    boards=2,
                    rope=1,
                    flint=2,
                    twigs=2,
                    log=4,
                    cutgrass=3,
                ),
            ),
            equipment=[dict(prefab="wateringcan", guid=88, equipped=False, usable=True)],
            recipes=dict(
                farm_plow_item=recipe(boards=3, rope=2, flint=2),
                farm_hoe=recipe(twigs=2, flint=2),
                wateringcan=recipe(boards=2, rope=1),
                birdcage=recipe(papyrus=2, goldnugget=6, seeds=2),
                boards=recipe(log=4),
                rope=recipe(cutgrass=3),
            ),
            farm=dict(
                near_home=True,
                plowing=False,
                fields=1,
                plants=5,
                dry=1,
                untended=2,
                empty_mounds=0,
                hoe_equipped=False,
                need_hammer=True,
                empty_can=True,
                water_trip="empty",
                trial_only=False,
                tile=dict(
                    weeds_or_rot=1,
                    nutrients=[2, 0, 4],
                    demand=[4, 4, 0],
                    wet=False,
                    counts=dict(tomato=3, potato=2),
                    family=dict(tomato=3, potato=2),
                    giants=1,
                    water_ready=False,
                ),
                options=[
                    dict(id="sow_91_tomato_seeds", action="farm_sow", seed="tomato_seeds"),
                    dict(id="fill_301", action="farm_fill", x=12, z=34),
                ],
            ),
            camp_facts=dict(农耕验收=dict(阶段="D8首收+备笼捕鸟", 已开田=True, 已捕鸟=False)),
        )
        before = json.dumps(obs, sort_keys=True)
        res = farm_status(obs)
        self.assertEqual(before, json.dumps(obs, sort_keys=True))

        self.assertEqual(res["weeds_or_rot"], 1)
        self.assertEqual(res["农耕验收"]["阶段"], "D8首收+备笼捕鸟")
        self.assertEqual(res["demand"], [4, 4, 0])
        self.assertEqual(res["water_trip"], "empty")
        self.assertTrue(res["随身种田工具"]["farm_hoe"])
        self.assertTrue(res["随身种田工具"]["wateringcan"])
        self.assertEqual(res["随身可播种子"], {"seeds": 3, "tomato_seeds": 4})
        self.assertEqual(res["田块养分与作物"]["缺肥维度"], ["催长", "堆肥"])
        self.assertEqual(res["田块养分与作物"]["巨型待敲"], 1)
        self.assertEqual(res["种田工具缺料试算"]["园艺锄"], {"已有": True})
        self.assertEqual(res["种田工具缺料试算"]["浇水壶"], {"已有": True})
        self.assertEqual(res["种田工具缺料试算"]["耕地机"]["还缺"], {})
        self.assertEqual(res["可执行田间选项"][0]["seed"], "tomato_seeds")
        self.assertEqual(res["可执行田间选项"][1]["x"], 12)
        blockers = res["田间阻塞提示"]
        self.assertTrue(any("farm_hoe" in b for b in blockers))
        self.assertTrue(any("farm_split" in b for b in blockers))
        self.assertTrue(any("farm_fill" in b for b in blockers))
        self.assertFalse(any("禁用园艺书" in b for b in blockers))
        self.assertIn("催熟量产", res["生长选择"])

        # Soon season change (<= 3 days) warns against opening new fields
        obs_soon = dict(
            world=dict(season="autumn", remaining_days_in_season=2, phase="day"),
            buddy=dict(prefab="wickerbottom", inventory={}),
            farm=dict(near_home=False, fields=0, plowing=False, options=[]),
        )
        res_soon = farm_status(obs_soon)
        self.assertTrue(any("未近营地8格内" in b for b in res_soon["田间阻塞提示"]))
        self.assertTrue(any("临近换季" in b for b in res_soon["田间阻塞提示"]))

    def test_early_sanity_opportunities_separate_actionable_from_unripe_and_reeds(self):
        obs = dict(
            world=dict(day=3, season="autumn", phase="dusk"),
            buddy=dict(
                prefab="wickerbottom",
                sanity=195.0,
                sanity_max=250.0,
                inventory=dict(petals=12, pigskin=1, rope=1),
            ),
            nearby=[
                dict(prefab="flower", product="petals", kind="pick", guid=501, can_take=True),
                dict(prefab="flower", product="petals", kind="pick", guid=502, can_take=True),
            ],
            farm=dict(near_home=True, fields=1, plants=4, ripe=0),
            recipes=dict(
                footballhat=dict(
                    supported=True,
                    known=False,
                    can_prototype=True,
                    ready=True,
                    ingredients=[dict(prefab="pigskin", count=1), dict(prefab="rope", count=1)],
                ),
                birdcage=dict(
                    supported=True,
                    known=False,
                    can_prototype=True,
                    ready=False,
                    ingredients=[dict(prefab="papyrus", count=2), dict(prefab="goldnugget", count=6)],
                ),
            ),
        )
        peer = dict(buddy=dict(prefab="wendy", hunger=60.0, inventory=dict(green_cap=1)))
        res = sanity_check(obs, {}, peer)
        self.assertEqual(res["状态"], "正常")
        self.assertIsNotNone(res["早期主动维护提示"])
        opps = res["当下可用回理智机会"]
        self.assertTrue(any("flowerhat" in s for s in opps))
        self.assertTrue(any("green_capx1" in s for s in opps))
        self.assertTrue(any("2朵花" in s for s in opps))
        self.assertIn("footballhat", res["零缺料二本原型"])
        self.assertNotIn("birdcage", res["零缺料二本原型"])
        excluded = res["不可计入今晚回理智"]
        self.assertTrue(any("在田未熟作物" in s for s in excluded))
        self.assertTrue(any("鸟笼" in s for s in excluded))

    def test_food_sharing_tracks_mashedpotatoes_seeds_and_two_person_meals(self):
        obs = dict(
            buddy=dict(
                prefab="wickerbottom",
                hunger=22.0,
                health=110.0,
                inventory=dict(potato=2, garlic=1, berries=1, potato_seeds=2, seeds=5),
            ),
            foods=[
                dict(prefab="potato_seeds", count=2, freshness="fresh", hunger_delta=9.5),
                dict(prefab="berries", count=1, freshness="fresh", hunger_delta=9.4),
            ],
            camp_work=dict(
                fixtures=[dict(building_id="building:90", prefab="cookpot", phase="ready", product="meatballs")]
            ),
        )
        peer = dict(buddy=dict(prefab="wendy", hunger=18.0, health=120.0, inventory={}))
        res = food_and_sharing(obs, peer)
        self.assertTrue(any("mashedpotatoes" in c for c in res["可做锅菜线索"]))
        self.assertEqual(res["应急鲜粮份数"], 1)
        self.assertEqual(res["留种专种(不计入应急粮)"], {"potato_seeds": 2})
        self.assertEqual(res["普通种子(不计入应急粮)"], 5)
        duo = res["双人分餐核对"]
        self.assertEqual(duo["待取熟锅数"], 1)
        self.assertIn("区分成菜/取出/递出/对方入包/吃下", duo["核对口径"])
        self.assertTrue(any("开锅前先定这一锅给谁" in w for w in duo["预警"]))

    def test_farm_status_away_visibility_and_existing_variety_expansion_notes(self):
        obs = dict(
            world=dict(season="autumn", remaining_days_in_season=12, phase="day"),
            buddy=dict(prefab="wickerbottom", inventory=dict(garlic_seeds=2)),
            farm=dict(
                near_home=False,
                fields=1,
                plants=0,
                options=[],
                verified=dict(last_seen_day=8, last_seen_plants=4, last_seen_counts=dict(potato=1, garlic=2, pumpkin=1)),
            ),
        )
        res = farm_status(obs)
        self.assertIn("不否定历史实绩", res["离田可见性说明"]["说明"])
        self.assertEqual(res["离田可见性说明"]["上次可见株数"], 4)
        self.assertEqual(res["离田可见性说明"]["上次可见品种"]["potato"], 1)
        notes = res["现有品种扩繁提示"]
        self.assertTrue(any("仅1株土豆" in n for n in notes))
        self.assertTrue(any("无鸟笼时照常留种复种与扩株" in n for n in notes))


if __name__ == "__main__":
    unittest.main()
