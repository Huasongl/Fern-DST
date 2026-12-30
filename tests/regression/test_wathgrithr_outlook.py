"""Offline contract for Wigfrid's personal outlook and field guide."""
import json
import unittest
from copy import deepcopy
from pathlib import Path

from team_capabilities.planning.character_play import character_play
from team_capabilities.planning.solo_build import camp_facts, role_guide
from team_capabilities.planning.wathgrithr_outlook import (
    WATHGRITHR_EXCLUSIVE_RECIPES,
    carnivore_diet_and_winter,
    gear_and_recipes,
    hunt_and_safety,
    outlook,
    stage_and_skills,
)


def recipe(**cost):
    return dict(supported=True, ingredients=[dict(prefab=p, count=n) for p, n in cost.items()])


def start(**stock):
    return dict(
        buddy=dict(prefab="wathgrithr", inventory=stock, health=190, health_max=200, in_light=True,
                   hunger=5, sanity=80, sanity_max=120),
        world=dict(phase="day"),
        recipes=dict(spear_wathgrithr=recipe(twigs=2, flint=2, goldnugget=2),
                     wathgrithrhat=recipe(goldnugget=2, rocks=2)),
    )


def equipped():
    return [dict(prefab="spear_wathgrithr", equipped=True, usable=True, durability=.30),
            dict(prefab="wathgrithrhat", equipped=True, usable=True, armor_percent=.85)]


class FieldGuide(unittest.TestCase):
    def test_guide_is_short_role_specific_and_preserves_field_lessons(self):
        skill = Path(__file__).resolve().parents[2] / ".agents/skills/play-dst"
        guide = role_guide(skill, "wathgrithr")
        self.assertLessEqual(len(guide), 4800)
        for phrase in ("wathgrithr", "空包", "战矛", "纯肉食", "桦栗果", "暗影兔", "48/120",
                       "兔王", "跨天", "开放兔洞", "活兔转肉", "perd", "drumstick", "出蛙有间隔",
                       "蛛网边缘", "网外", "tallbirdnest", "活鸟", "地面掉落", "3u", "背包空格",
                       "叶肉", "怪物肉", "flowerhat", "petals", "meatballs", "frogglebunwich",
                       "birdcage", "baconeggs", "perogies", "bonestew", "icebox", "beefalohat",
                       "heatrock", "150饱食", "20 天", "交接", "character_skills.offer",
                       "wathgrithr_arsenal_helmet_3", "wathgrithr_shield", "saddle_wathgrithr",
                       "spear_wathgrithr_lightning", "wathgrithr_stage", "17/50/84", "active_songs",
                       "carried_songs", "singable_now", "use_inventory_item"):
            self.assertIn(phrase, guide)
        self.assertNotRegex(guide, r"buddy\d|肥鱼|阿吉|小克|小妮|[单双四]人队|向[东西南北]|第\d+天")
        for role, marker in (("wendy", "温蒂的营地复盘"), ("wickerbottom", "薇克巴顿的园艺量产循环")):
            other = role_guide(skill, role)
            self.assertIn(marker, other)
            self.assertNotIn(marker, guide)
            self.assertNotIn("wathgrithr_stage", other)


class WigfridPlanning(unittest.TestCase):
    def test_camp_uses_personal_outlook_and_supported_recipes(self):
        obs = start(charcoal=2, froglegs=1)
        exclusive = (*WATHGRITHR_EXCLUSIVE_RECIPES, "battlesong_lunaraligned", "battlesong_shadowaligned")
        obs["recipes"].update({name: dict(supported=True, ready=False) for name in exclusive})
        obs["recipes"]["cookpot"] = recipe(charcoal=6)
        obs["capabilities"] = ["cook_meal", "farm_plot"]
        obs["camp_work"] = dict(available=True, meals=[
            dict(product="meatballs", ingredients=["berries"] * 3 + ["froglegs"])])
        board = dict(world_map=dict(field_notes=[dict(prefab="beefalo")]))
        row = dict(observation=obs, current_task_board=board)
        peer = start(goldnugget=10)
        facts = camp_facts(row, peers=(peer,))
        self.assertEqual(facts["出门核对"], outlook(obs, board, peer))
        self.assertIn("备冬复查", facts)
        self.assertIn("随身分餐", facts)
        self.assertEqual(facts["制炭复查"]["按随身首锅缺炭"], 4)
        self.assertEqual(facts["建设试算"]["合计还缺"], {"charcoal": 4})
        self.assertEqual(facts["备餐估算（扣除试算用料，任选其一）"][0]["还缺"], {"berries": 3})
        self.assertTrue({"田间操作", "农耕验收", "移栽复查"}.isdisjoint(facts))
        self.assertEqual(set(facts["单件配方"]), {*exclusive, "cookpot"})
        obs["recipes"]["wathgrithr_shield"]["supported"] = False
        self.assertNotIn("wathgrithr_shield", camp_facts(row)["单件配方"])

    def test_character_reports_observed_stage_and_song_readiness_without_mutation(self):
        obs = start()
        row = dict(observation=obs)
        self.assertFalse(character_play(row)["舞台与战歌"]["可用物品动作"])
        obs["capabilities"] = ["use_inventory_item"]
        obs["wathgrithr_stage"] = dict(inspiration=60, available_slots=2,
                                       active_songs=["battlesong_durability"], singable_now=["battlesong_new"])
        ready = {name: False for name in WATHGRITHR_EXCLUSIVE_RECIPES}
        ready["battlesong_new"] = True
        obs["recipes"] = {name: dict(ready=value) for name, value in ready.items()}
        obs["recipes"]["spear"] = dict(ready=True)
        before = deepcopy(row)
        play = character_play(row)
        self.assertEqual(play["装备配方就绪"], ready)
        stage = play["舞台与战歌"]
        self.assertTrue(stage["可用物品动作"])
        self.assertIn("use_inventory_item", stage["说明"])
        for key, value in obs["wathgrithr_stage"].items():
            self.assertEqual(stage[key], value)
        stage["active_songs"].clear()
        self.assertEqual(row, before)

    def test_other_roles_ignore_wigfrid_observations(self):
        for who in ("wickerbottom", "wendy"):
            with self.subTest(who=who):
                obs = start()
                obs["buddy"]["prefab"] = who
                obs["recipes"] = {}
                row = dict(observation=obs)
                baseline = camp_facts(row), character_play(row)
                obs["wathgrithr_stage"] = dict(inspiration=90, available_slots=3)
                obs["recipes"] = dict(wathgrithr_shield=recipe(goldnugget=4), battlesong_healthgain=recipe())
                facts, play = camp_facts(row), character_play(row)
                self.assertEqual((facts, play), baseline)
                self.assertNotIn("舞台与战歌", play)
                self.assertTrue({"装备与配方", "肉食与备冬", "战歌与技能", "猎场与安全"}.isdisjoint(facts["出门核对"]))


class WigfridOutlook(unittest.TestCase):
    def test_starting_loadout_vs_empty_bag(self):
        empty = outlook(start())
        self.assertFalse(empty["装备与配方"]["武器"])
        self.assertFalse(empty["肉食与备冬"]["生肉待加工"])
        costs = empty["装备与配方"]["单件配方"]
        self.assertEqual(costs["spear_wathgrithr"]["还缺"], dict(twigs=2, flint=2, goldnugget=2))
        self.assertEqual(costs["wathgrithrhat"]["还缺"], dict(goldnugget=2, rocks=2))
        obs = start(meat=4)
        obs["equipment"] = equipped()
        full = outlook(obs)
        weapon = full["装备与配方"]["武器"][0]
        self.assertTrue(weapon["equipped"] and weapon["usable"])
        self.assertFalse(weapon["耐久低"])
        self.assertEqual(full["装备与配方"]["头盔"][0]["armor_percent"], .85)
        self.assertEqual(full["肉食与备冬"]["生肉待加工"], {"meat": 4})
        self.assertEqual(full["肉食与备冬"]["即食饱食"], 0)

    def test_shield_and_bag_only_gear_do_not_hide_wear(self):
        obs = start(spear=1, wathgrithr_shield=1)
        self.assertIsNone(gear_and_recipes(obs)["圆盾"][0]["usable"])
        self.assertFalse(hunt_and_safety(obs)["有可用武器"])
        obs["equipment"] = [dict(prefab="wathgrithr_shield", usable=True, equipped=True,
                                 durability_percent=.29)]
        self.assertTrue(gear_and_recipes(obs)["圆盾"][0]["耐久低"])
        self.assertTrue(hunt_and_safety(obs)["有可用武器"])
        obs["equipment"][0]["durability_percent"] = 0
        self.assertFalse(hunt_and_safety(obs)["有可用武器"])

    def test_observed_unlocked_recipes_use_personal_materials_and_buffer(self):
        obs = start(goldnugget=2, beefalowool=2, papyrus=1, cutreeds=3)
        recipes = obs["recipes"]
        for name in WATHGRITHR_EXCLUSIVE_RECIPES:
            recipes.setdefault(name, recipe(goldnugget=3))
        recipes.update(wathgrithr_improvedhat=recipe(goldnugget=2, beefalowool=2, marble=1),
                       wathgrithr_shield=recipe(goldnugget=4, beefalowool=3),
                       birdcage=recipe(goldnugget=6, papyrus=2, seeds=2),
                       papyrus=recipe(cutreeds=4), heatrock=dict(buffered=True),
                       beefalohat=recipe(horn=1, beefalowool=8), icebox=recipe(gears=1),
                       battlesong_test=dict(locked=True), battlesong_unknown=dict(supported=False))
        costs = gear_and_recipes(obs)["单件配方"]
        self.assertEqual(set(costs), set(WATHGRITHR_EXCLUSIVE_RECIPES) |
                         {"icebox", "heatrock", "beefalohat", "birdcage"})
        self.assertEqual(costs["wathgrithr_improvedhat"]["还缺"], dict(marble=1))
        self.assertEqual(costs["wathgrithr_shield"]["还缺"], dict(goldnugget=2, beefalowool=1))
        self.assertEqual(costs["birdcage"]["还缺"], dict(goldnugget=4, cutreeds=1, seeds=2))
        self.assertEqual(costs["heatrock"]["还缺"], {})

    def test_hungry_with_gold_can_fight_or_mine_but_danger_still_matters(self):
        obs = start(froglegs=1)
        obs.update(equipment=equipped(), work_targets=[dict(work="MINE", prefab="rock2", guid=8)])
        safe = hunt_and_safety(obs)
        self.assertEqual(safe["可见金矿"][0]["guid"], 8)
        self.assertEqual(safe["接战警示"], [])
        self.assertIn("低饱食不单独否决接战或挖金", safe["判断"])
        self.assertTrue(carnivore_diet_and_winter(obs)["烤肉失败不阻塞采矿采集"])
        obs.update(escape=True, enemies=[dict(prefab="hound", targeting_buddy=True)])
        obs["buddy"].update(health=25, in_light=False)
        obs["equipment"][1]["armor_percent"] = 0
        alerts = hunt_and_safety(obs)["接战警示"]
        for reason in ("低血量", "头盔破损或耐久低", "脚下缺光", "正在避险", "近敌或追击"):
            self.assertIn(reason, alerts)

    def test_daylight_clues_live_targets_and_unclaimed_drops_are_independent(self):
        obs = start()
        board = dict(world_map=dict(field_notes=[dict(prefab="tallbirdnest", x=2), dict(prefab="tallbird")]))
        obs["perception"] = dict(pois=[dict(prefab=p) for p in
                                      ("pond", "spiderden", "beefalo", "lightninggoat", "statueglommer")])
        old = hunt_and_safety(obs, board)
        self.assertEqual(old["历史目击需复查"][0]["prefab"], "tallbirdnest")
        self.assertEqual(len(old["现场地标"]), 5)
        self.assertEqual(old["可见活物"], [])
        obs["enemies"] = [dict(prefab="tallbird", guid=88, health=100)]
        self.assertEqual(hunt_and_safety(obs, board)["可见活物"][0]["guid"], 88)
        obs["enemies"][0]["health"] = 0
        obs["nearby"] = [dict(kind="pickup", product=p, can_take=True) for p in ("meat", "gears", "goldnugget")]
        report = outlook(obs, board)
        self.assertFalse(report["猎场与安全"]["可见活物"])
        self.assertEqual(len(report["猎场与安全"]["地面战利品未入包"]), 3)
        self.assertFalse(report["肉食与备冬"]["生肉待加工"])
        self.assertEqual(report["装备与配方"]["单件配方"]["wathgrithrhat"]["还缺"]["goldnugget"], 2)

    def test_raw_meat_veggies_roast_range_and_shadow_threshold(self):
        obs = start(berries=3, log=2, cutgrass=2, monstermeat=1)
        obs["foods"] = [dict(prefab=p, hunger_delta=12.5, count=1) for p in
                        ("berries", "berries_cooked", "carrot", "carrot_cooked", "acorn", "acorn_cooked",
                         "tomato", "froglegs", "monstermeat", "plantmeat", "pondfish", "fishmeat_small")]
        diet = carnivore_diet_and_winter(obs)
        self.assertEqual(diet["即食饱食"], 0)
        self.assertEqual(diet["独立纯肉冬粮缺口"], 150)
        self.assertEqual(diet["可入锅填料（蛋与即食不重复计）"]["berries"], 3)
        self.assertEqual(sum(diet["生肉待加工"].values()), 5)
        self.assertTrue(diet["缺火待烤"])
        self.assertEqual(diet["营火还缺"], {"cutgrass": 1})
        self.assertFalse(diet["可建营火"])
        obs["buddy"]["inventory"]["cutgrass"] = 3
        self.assertTrue(carnivore_diet_and_winter(obs)["可建营火"])
        obs["recipes"]["campfire"] = dict(ready=False)
        self.assertFalse(carnivore_diet_and_winter(obs)["可建营火"])
        obs["buddy"]["inventory"].pop("log")
        obs["recipes"]["campfire"]["buffered"] = True
        self.assertTrue(carnivore_diet_and_winter(obs)["可建营火"])
        for lit, distance, usable in ((True, 3.01, False), (False, 2, False), (True, 3, True)):
            obs["refueling"] = dict(targets=[dict(prefab="campfire", lit=lit, distance=distance)])
            self.assertEqual(carnivore_diet_and_winter(obs)["三单位内有亮火"], usable)
        for sanity, cap, warning in ((48, 120, True), (49, 120, False), (39, 100, True), (41, 100, False)):
            obs["buddy"].update(sanity=sanity, sanity_max=cap)
            self.assertEqual(carnivore_diet_and_winter(obs)["暗影兔预警"], warning)

    def test_only_verified_meals_supply_winter_hunger(self):
        obs = start(meatballs=10, bird_egg_cooked=1)
        obs["foods"] = [dict(prefab="baconeggs", count=1, hunger_delta=75),
                        dict(prefab="bird_egg_cooked", count=1, hunger_delta=12.5),
                        dict(prefab="cookedmeat", count=2, hunger_delta=25),
                        dict(prefab="meatballs", count=2, hunger_delta=62.5, container_guid=46),
                        dict(prefab="bonestew", count=1, hunger_delta=150, freshness="spoiled")]
        diet = carnivore_diet_and_winter(obs)
        self.assertEqual(diet["即食饱食"], 137.5)
        self.assertEqual(diet["独立纯肉冬粮缺口"], 12.5)
        obs["foods"].append(dict(prefab="meatballs", count=1, hunger_delta=62.5))
        self.assertEqual(carnivore_diet_and_winter(obs)["独立纯肉冬粮缺口"], 0)

    def test_night_and_dusk_light_overlap_reserves_and_darkness(self):
        obs = start()
        obs.update(equipment=[dict(prefab="torch", equipped=True, fuel_percent=.4),
                              dict(prefab="torch", equipped=False, fuel_percent=.2),
                              dict(prefab="torch", usable=False, fuel_percent=1)],
                   refueling=dict(targets=[dict(prefab="firepit", distance=3, lit=True, burn_seconds=45)]))
        for phase in ("night", "dusk"):
            obs["world"].update(phase=phase, seconds_until_next_phase=70)
            light = hunt_and_safety(obs)["照明"]
            self.assertEqual(light["手持秒"], 30)
            self.assertEqual(light["可覆盖秒"], 60)
            self.assertEqual(light["本相位缺秒"], 10)
        obs["buddy"]["in_light"] = False
        obs["equipment"][0]["burn_seconds"] = 10
        self.assertEqual(hunt_and_safety(obs)["照明"]["可覆盖秒"], 25)
        self.assertIn("脚下缺光", hunt_and_safety(obs)["接战警示"])

    def test_solo_and_party_same_personal_budget_without_input_mutation(self):
        obs = start(goldnugget=1, twigs=2, flint=2)
        peer = start(goldnugget=20, meat=4, marble=1, meatballs=3)
        peer["foods"] = [dict(prefab="meatballs", count=3, hunger_delta=62.5)]
        board = dict(world_map=dict(field_notes=[dict(prefab="beefalo")]))
        obs["character_skills"] = dict(offer="current", options=[dict(id="wathgrithr_arsenal_shield_1")])
        snapshot = deepcopy((obs, board, peer))
        solo = outlook(obs, board)
        party = outlook(obs, board, peer)
        self.assertIn("队友随身未交接，不计入本人配方", party.pop("交接"))
        solo.pop("交接")
        self.assertEqual(party, solo)
        self.assertEqual(party["装备与配方"]["单件配方"]["spear_wathgrithr"]["还缺"], {"goldnugget": 1})
        self.assertEqual(party["肉食与备冬"]["独立纯肉冬粮缺口"], 150)
        self.assertEqual(party["战歌与技能"]["分支材料"]["marble"], 0)
        json.dumps(party, allow_nan=False)
        party["战歌与技能"]["技能树"]["options"].clear()
        self.assertEqual((obs, board, peer), snapshot)

    def test_inspiration_observed_slots_and_song_deduplication(self):
        obs = start()
        self.assertIsNone(stage_and_skills(obs)["常驻槽数"])
        for inspiration, slots in ((0, 0), (20, 1), (60, 2), (90, 3)):
            obs["wathgrithr_stage"] = dict(inspiration=inspiration, max=100)
            self.assertEqual(stage_and_skills(obs)["常驻槽数"], slots)
            self.assertTrue(stage_and_skills(obs)["槽数为估算"])
        active, heal, taunt = "battlesong_durability", "battlesong_healthgain", "battlesong_instant_taunt"
        obs["wathgrithr_stage"].update(available_slots=2, active_songs=[active, active],
                                       carried_songs=[active, dict(prefab=heal), heal, taunt],
                                       singable_now=[active, heal, "battlesong_sanitygain"])
        facts = stage_and_skills(obs)
        self.assertEqual(facts["常驻槽数"], 2)
        self.assertFalse(facts["槽数为估算"])
        self.assertEqual(facts["在唱"], [active])
        self.assertEqual(facts["当前可唱"], [heal])
        obs["wathgrithr_stage"]["singable_now"] = {taunt: True, heal: False}
        self.assertEqual(stage_and_skills(obs)["当前可唱"], [taunt])
        del obs["wathgrithr_stage"]["singable_now"]
        self.assertEqual(stage_and_skills(obs)["当前可唱"], [])
        obs["wathgrithr_stage"]["carried_songs"] = [dict(prefab=taunt, singable_now=True)]
        self.assertEqual(stage_and_skills(obs)["当前可唱"], [taunt])
        obs["wathgrithr_stage"]["singable_now"] = False
        self.assertEqual(stage_and_skills(obs)["当前可唱"], [])

    def test_offers_are_facts_not_skill_choices(self):
        obs = start(marble=1, beefalowool=3, lightninggoathorn=2)
        options = [dict(id=f"wathgrithr_arsenal_{branch}_1") for branch in ("shield", "helmet", "spear")]
        obs["character_skills"] = dict(prefab="wathgrithr", available=1, offer="current", options=options,
                                      active=["wathgrithr_beefalo_1"])
        facts = stage_and_skills(obs)
        self.assertEqual(facts["分支材料"], obs["buddy"]["inventory"])
        self.assertEqual(facts["技能树"]["options"], options)
        self.assertEqual(facts["技能树"]["active"], ["wathgrithr_beefalo_1"])
        self.assertEqual(facts["技能树"]["available"], 1)
        self.assertEqual(facts["技能树"]["offer"], "current")
        self.assertNotIn("skill_choice", facts)
        obs["character_skills"]["prefab"] = "wendy"
        self.assertEqual(stage_and_skills(obs)["技能树"], {})
