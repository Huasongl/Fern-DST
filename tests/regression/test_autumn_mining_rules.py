"""Regression tests for the 5 autumn-mining local-rule improvements."""
import tempfile
import unittest
from pathlib import Path

from team_capabilities.camp.buddy_camp_dispatch import CampDispatch, DEFAULTS
from team_capabilities.camp.buddy_camp_projects import CampProjects
from team_capabilities.camp.buddy_foundation import site_threat
from team_capabilities.camp.buddy_supply import (
    carried_hunger_points,
    effective_hunger_ratio,
    enemy_risk_level,
    expedition_risk,
    hunger_ready,
)
from team_capabilities.expedition.buddy_gather import safe_mining_window, safe_work_health
from team_capabilities.expedition.buddy_gold19 import mining_step, science_safe
from team_capabilities.expedition.buddy_quarry import QuarryTrip
from team_capabilities.expedition.buddy_salvage19 import Salvage
from team_capabilities.perception.buddy_goal_memory import GoalJournal, ScienceMemory
from . import test_camp_steward as fixtures
from .test_production_rules import recipe
from .test_squad4_handoff_and_evening import sync_household


class AutumnMiningRulesTest(unittest.TestCase):
    def setUp(self):
        s = self.s = fixtures.StewardTest()
        s.setUp()
        s.lab()
        self.tmp = tempfile.TemporaryDirectory()
        self.journal_path = Path(self.tmp.name) / "camp_goals.sqlite3"
        self.journal = GoalJournal(self.journal_path)
        self.d = CampDispatch(journal=self.journal)
        self.now = 100
        s.o["world"].update(day=6, phase="day", seconds_until_next_phase=180)
        s.a["world"].update(day=6, phase="day", seconds_until_next_phase=180)
        for row in s.team.values():
            obs = row.get("observation") or {}
            if obs.get("world"):
                obs["world"]["day"] = 6
            obs["sampled_at"] = 100
        s.o["recipes"]["firepit"] = recipe("firepit", dict(rocks=12, log=2), placement=True, ready=True)
        s.a["recipes"]["pickaxe"] = recipe("pickaxe", dict(flint=2, twigs=2), ready=True)
        s.a["buddy"]["inventory"].update(torch=1)
        s.a["equipment"] = [
            dict(guid=801, prefab="torch", usable=True, fuel_percent=0.9),
            dict(guid=811, prefab="pickaxe", tools=["MINE"], usable=True),
        ]

    def tearDown(self):
        self.journal.close()
        self.journal.thread.join(timeout=2)
        self.tmp.cleanup()

    def plan(self, busy=()):
        self.now += 5
        sync_household(self.s.team, self.now)
        orders = self.d.plan(self.s.team, self.now, DEFAULTS, busy=busy)
        for k in orders:
            self.d.board(k, self.s.team[k])
        return {k: t for k, (title, t) in orders.items() if title == "营地建设"}

    def test_1_passive_frogs_allow_mining_unless_chased_swarming_or_raining(self):
        s = self.s
        o = s.a
        # Day 6: passive frog (Lua emits hostile=False, targeting_buddy=False) at distance 6 -> allow detour mining
        o["enemies"] = [dict(prefab="frog", distance=6.0, hostile=False, targeting_buddy=False, targeting_owner=False)]
        self.assertEqual(enemy_risk_level(o["enemies"][0]), "cautious")
        self.assertFalse(expedition_risk(o))
        self.assertFalse(site_threat(o))
        self.assertTrue(science_safe(s.team["buddy3"]))
        step = self.plan(busy={"buddy2"}).get("buddy3")
        self.assertIsNotNone(step)
        self.assertEqual(step["prefab"], "rocks")

        # Actively chasing frog -> critical risk, block
        o["enemies"] = [dict(prefab="frog", distance=6.0, hostile=True, targeting_buddy=True)]
        self.assertEqual(enemy_risk_level(o["enemies"][0]), "critical")
        self.assertTrue(expedition_risk(o))
        self.assertNotIn("buddy3", self.plan(busy={"buddy2"}))

        from team_capabilities.survival.buddy_spring_summer import _collect_spring_hazards
        from team_capabilities.perception.frog_risk import nearby_frogs
        o["enemies"] = [dict(prefab="frog", guid=i, distance=3.0, hostile=False) for i in range(9)]
        self.assertFalse(expedition_risk(o))
        self.assertIn("buddy3", self.plan(busy={"buddy2"}))
        second = dict(enemies=[dict(prefab="frog", guid=70+i) for i in range(8)])
        self.assertFalse(_collect_spring_hazards([("a",o),("b",second)])["frog_rain_alert"])
        self.assertEqual(nearby_frogs(dict(o,perception=dict(hazards=o["enemies"]))),9)
        o["enemies"].append(dict(prefab="frog", guid=99, distance=8, hostile=False))
        self.assertTrue(expedition_risk(o))
        self.assertNotIn("buddy3", self.plan(busy={"buddy2"}))
        o["enemies"] = []
        o["world"]["frog_rain"] = True
        self.assertTrue(expedition_risk(o))
        self.assertTrue(_collect_spring_hazards([("a",o)])["frog_rain"])
        o["world"]["frog_rain"] = False

        # Hostile spider -> always block
        o["enemies"] = [dict(prefab="spider", distance=10.0, hostile=True, targeting_buddy=False)]
        self.assertEqual(enemy_risk_level(o["enemies"][0]), "hostile")
        self.assertTrue(expedition_risk(o))
        self.assertNotIn("buddy3", self.plan(busy={"buddy2"}))

    def test_2_low_health_allows_safe_mining_but_keeps_critical_guard(self):
        s = self.s
        s.a["world"]["day"] = 10
        s.o["world"]["day"] = 10
        # Day 10: HP 55/150 (36.7%) -> safe mining allowed
        s.a["buddy"].update(health=55, health_max=150)
        self.assertTrue(safe_work_health(s.a["buddy"]))
        self.assertTrue(safe_mining_window(s.team["buddy3"]))
        self.assertTrue(science_safe(s.team["buddy3"]))
        step = self.plan(busy={"buddy2"}).get("buddy3")
        self.assertIsNotNone(step)
        self.assertEqual(step["prefab"], "rocks")

        # Critical HP 30/150 (20%) -> blocked
        s.a["buddy"].update(health=30, health_max=150)
        self.assertFalse(safe_work_health(s.a["buddy"]))
        self.assertNotIn("buddy3", self.plan(busy={"buddy2"}))

        # Penalty-capped revived HP (45/50) -> allowed
        s.a["buddy"].update(health=45, health_max=50)
        self.assertTrue(safe_work_health(s.a["buddy"]))

    def test_3_long_term_mining_persists_and_resumes_after_interruption(self):
        s = self.s
        step = self.plan(busy={"buddy2"}).get("buddy3")
        self.assertEqual(step["prefab"], "rocks")
        task = self.d.board("buddy3", s.team["buddy3"])["tasks"][0]
        self.d.accepted("buddy3", s.team["buddy3"], task, self.now)

        # Persist via GoalJournal and verify across SQLite reload
        self.d.memory.state = dict(self.d.memory.state or {}, mining_plans=dict(self.d.memory.mining_plans))
        self.d.memory.save(self.now + 11, force=True)
        self.journal.jobs.join()
        j2 = GoalJournal(self.journal_path)
        try:
            reloaded = ScienceMemory(j2)
            reloaded.start(s.team, self.now + 12)
            j2.jobs.join()
            reloaded.start(s.team, self.now + 12)
            self.assertIn("buddy3", reloaded.mining_plans)
            self.assertEqual(reloaded.mining_plans["buddy3"]["prefab"], "rocks")
        finally:
            j2.close()
            j2.thread.join(timeout=2)

        # Interrupted by escape -> paused, plan preserved
        s.a["escape"] = True
        self.assertNotIn("buddy3", self.plan(busy={"buddy2"}))
        self.assertIn("buddy3", self.d.memory.mining_plans)

        # Danger clears + tree nearby -> resumes rocks mining first
        s.a["escape"] = False
        s.tree(s.a)
        resumed = self.plan(busy={"buddy2"}).get("buddy3")
        self.assertIsNotNone(resumed)
        self.assertEqual(resumed["prefab"], "rocks")

    def test_4_lost_pickaxe_recovers_ground_defers_to_salvage_or_recrafts(self):
        s = self.s
        s.a["world"]["day"] = 14
        s.o["world"]["day"] = 14
        # Lost pickaxe after death
        s.a["buddy"]["inventory"].pop("pickaxe", None)
        s.a["equipment"] = [dict(guid=801, prefab="torch", usable=True, fuel_percent=0.9)]
        s.a["buddy"]["inventory"].update(flint=4, twigs=4)

        # Case A: Ground pickaxe visible -> recover first
        s.a["nearby"] = [dict(guid=901, prefab="pickaxe", product="pickaxe", kind="pickup",
                              can_take=True, distance=4, x=2, z=1)]
        sync_household(s.team, self.now)
        caps = set(s.a["capabilities"]) | {"inventory"}
        _, rec = mining_step(s.team["buddy3"], "buddy3", caps, "rocks", 6)
        self.assertEqual(rec["pickup_guid"], 901)

        # Case B: Salvage tracks recoverable pickaxe -> defer crafting
        s.a["nearby"] = []
        salv = Salvage()
        salv.drops.append(dict(owner="buddy3", pos=dict(x=20, z=10), items={"pickaxe": 1},
                               at=self.now, tries={}, inspect=True, rebind=False))
        self.assertTrue(salv.has_recoverable("buddy3"))
        s.team["buddy3"]["_salvage_pickaxe"] = True
        self.assertIsNone(mining_step(s.team["buddy3"], "buddy3", caps, "rocks", 6))

        # Case C: No salvage, ready recipe -> re-craft pickaxe immediately
        s.team["buddy3"]["_salvage_pickaxe"] = False
        step = self.plan(busy={"buddy2"}).get("buddy3")
        self.assertIsNotNone(step)
        self.assertEqual(step.get("recipe_id"), "pickaxe")

        # Case D: Missing flint -> gather flint to rebuild pickaxe
        s.a["buddy"]["inventory"]["flint"] = 0
        s.a["recipes"]["pickaxe"] = recipe("pickaxe", dict(flint=2, twigs=2), ready=False)
        step2 = self.plan(busy={"buddy2"}).get("buddy3")
        self.assertIsNotNone(step2)
        self.assertEqual(step2.get("prefab"), "flint")

    def test_5_carried_rations_enable_mining_and_respect_carnivore_diet(self):
        s = self.s
        s.a["world"]["day"] = 4
        s.o["world"]["day"] = 4
        s.a["buddy"]["position"] = dict(x=35, z=0)

        # Raw 42% hunger with NO carried food -> blocked
        s.a["buddy"].update(hunger=63, hunger_max=150)
        s.a["foods"] = []
        self.assertFalse(hunger_ready(s.a, 0.50, min_raw=0.35))
        self.assertFalse(science_safe(s.team["buddy3"]))
        self.assertNotIn("buddy3", self.plan(busy={"buddy2"}))

        # Raw 42% hunger + 3 berries (+37.5 -> 67% effective) -> allowed!
        s.a["buddy"]["inventory"]["berries"] = 3
        s.a["foods"] = [dict(prefab="berries", count=3, hunger_delta=12.5, health_delta=0, sanity_delta=0)]
        self.assertAlmostEqual(carried_hunger_points(s.a), 37.5)
        self.assertGreater(effective_hunger_ratio(s.a), 0.65)
        self.assertTrue(hunger_ready(s.a, 0.50, min_raw=0.35))
        self.assertTrue(science_safe(s.team["buddy3"]))
        sync_household(s.team, self.now)
        direct = CampProjects().orders(s.team, self.now, DEFAULTS, busy={"buddy2"})
        self.assertEqual(direct["buddy3"]["prefab"], "rocks")

        # Raw hunger below 35% floor (45/150 = 30%) -> still blocked even with rations
        s.a["buddy"].update(hunger=45, hunger_max=150)
        self.assertFalse(hunger_ready(s.a, 0.50, min_raw=0.35))

        # Wathgrithr diet check: berries don't count, meatballs do
        s.a["buddy"].update(prefab="wathgrithr", hunger=63, hunger_max=150)
        self.assertEqual(carried_hunger_points(s.a), 0.0)
        self.assertFalse(hunger_ready(s.a, 0.50, min_raw=0.35))
        s.a["buddy"]["inventory"]["meatballs"] = 1
        s.a["foods"].append(dict(prefab="meatballs", count=1, hunger_delta=62.5, health_delta=3, sanity_delta=5))
        self.assertGreaterEqual(carried_hunger_points(s.a), 62.5)
        self.assertTrue(hunger_ready(s.a, 0.50, min_raw=0.35))


if __name__ == "__main__":
    unittest.main()
