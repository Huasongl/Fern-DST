"""Regression tests for wild camp anchor recognition and pre-build camp site evaluation."""
import unittest

from team_capabilities.camp.buddy_camp import base_plan
from team_capabilities.camp.buddy_camp_steward import _home
from team_capabilities.camp.buddy_foundation import camp_anchor, evaluate_camp_site, foundation_hint, idle_foundation
from team_capabilities.camp import solo_kitchen
from . import test_solo_kitchen
from .test_production_rules import recipe
from .test_squad4_handoff_and_evening import sync_household


def _grid_cells(cx, cz, *, radius=16, step=4, water_fn=None, room_type="Plain"):
    cells = []
    for dx in range(-radius, radius + 1, step):
        for dz in range(-radius, radius + 1, step):
            x, z = cx + dx, cz + dz
            if dx * dx + dz * dz <= radius * radius:
                is_water = water_fn(x, z) if water_fn else False
                cells.append(dict(x=x, z=z, land=not is_water, room_type=room_type))
    return cells


class CampAnchorAndSiteTest(unittest.TestCase):
    def test_wild_researchlab_becomes_camp_center_and_never_duplicates(self):
        """Replays real game: portal at (-222,202), wild researchlab at (-98.45,247.73), home unset."""
        portal = dict(id="building:103228", prefab="multiplayer_portal", x=-222.0, z=202.0, status="unconfirmed")
        wild_lab = dict(id="building:118601", prefab="researchlab", x=-98.45, z=247.73, status="unconfirmed", arrived=False)
        o = dict(
            world=dict(world_id="w1", day=2, phase="day", season="autumn", remaining_days_in_season=19, seconds_until_next_phase=200),
            buddy=dict(guid=118159, prefab="wendy", position=dict(x=-192.0, z=248.0),
                       health=150, health_max=150, hunger=100, hunger_max=150, sanity=200, sanity_max=200,
                       inventory=dict(log=7, rocks=4, goldnugget=1, torch=1, twigs=8, cutgrass=12)),
            places=dict(buildings=[portal, wild_lab]),
            capabilities=["home", "visit_building", "move", "place", "craft", "collect"],
            recipes=dict(
                researchlab=recipe("researchlab", dict(log=4, rocks=4, goldnugget=1), placement=True, ready=True),
                firepit=recipe("firepit", dict(rocks=12, log=2), placement=True, ready=False),
            ),
            equipment=[dict(guid=1, prefab="torch", usable=True, fuel_percent=0.9)],
            enemies=[],
            perception=dict(hazards=[], pois=[], cells=[]),
            structures=[],
        )

        # 1. camp_anchor resolves to wild_lab (132 tiles from portal), NOT portal!
        anchor = camp_anchor(o, None, portal)
        self.assertEqual(anchor["id"], "building:118601")
        self.assertEqual(anchor["prefab"], "researchlab")

        # 2. base_plan centers on wild_lab, does NOT recommend building another researchlab,
        #    and guides returning to set_home instead of falsely claiming researchlab is missing.
        plan = base_plan(o, {}, [], portal)
        self.assertEqual(plan["家附近"], [-98.45, 247.73])
        self.assertIn("回营设家", plan)
        self.assertEqual(plan["回营设家"]["id"], "building:118601")
        proposed_prefabs = [item.get("目标") for item in plan.get("按序推进", [])]
        self.assertNotIn("researchlab", proposed_prefabs)

        # 3. Once buddy walks close and observes wild_lab, base_plan directly proposes set_home!
        wild_lab["status"] = "observed"
        wild_lab["arrived"] = True
        o["buddy"]["position"] = dict(x=-98.0, z=247.0)
        plan_seen = base_plan(o, {}, [], portal)
        self.assertEqual(plan_seen["先设家"], dict(type="set_home", anchor_id="building:118601"))

    def test_solo_wendy_wild_lab_triggers_visit_then_set_home_and_kitchen_stage(self):
        sk = test_solo_kitchen.SoloKitchen()
        sk.setUp()
        # Portal at (-222, 202), wild researchlab at (-98, 248), home NOT yet set!
        sk.o["places"].pop("home", None)
        sk.f.row["camp_portal"] = dict(id="building:103228", prefab="multiplayer_portal", x=-222.0, z=202.0)
        wild_lab = dict(id="building:118601", prefab="researchlab", x=-98.0, z=248.0, status="unconfirmed", arrived=False)
        sk.o["places"]["buildings"] = [
            dict(id="building:103228", prefab="multiplayer_portal", x=-222.0, z=202.0, status="unconfirmed"),
            wild_lab,
        ]
        sk.o["capabilities"].append("home")
        sk.b["position"] = dict(x=-192.0, z=248.0)
        sk.b["hunger"] = 120
        sync_household(sk.f.rows, 100)

        # Steward _home and solo_kitchen.stage both recognize the wild researchlab immediately
        self.assertEqual(_home(sk.f.row)["id"], "building:118601")
        self.assertEqual(solo_kitchen.stage(sk.f.row), "build")

        # Far from wild lab -> solo_kitchen sends Wendy to visit_building her wild lab
        step = sk.plan()
        self.assertEqual(step, dict(type="visit_building", building_id="building:118601"))

        # Arrived at wild lab -> solo_kitchen sets home on building:118601
        sk.b["position"] = dict(x=-98.0, z=247.0)
        wild_lab.update(status="observed", arrived=True)
        step2 = sk.plan()
        self.assertEqual(step2, dict(type="set_home", anchor_id="building:118601"))

        # Once home is set, idle_foundation never duplicates researchlab
        sk.o["places"]["home"] = dict(id="home:1", anchor_id="building:118601", x=-98.0, z=248.0, prefab="researchlab")
        self.assertIsNone(idle_foundation(sk.f.row, "buddy1"))

    def test_site_evaluation_flags_coastal_and_hazard_spots_and_recommends_open_portal(self):
        # Coastal spot (-98, 248) with ~28% water (matching real game's 25.5% coast) vs open portal (-222, 202)
        coastal_cells = _grid_cells(-98, 248, water_fn=lambda x, z: x >= -90, room_type="Plain")
        portal_cells = _grid_cells(-222, 202, water_fn=None, room_type="START")
        portal = dict(id="building:103228", prefab="multiplayer_portal", x=-222.0, z=202.0)
        o = dict(
            world=dict(day=2, phase="day"),
            buddy=dict(position=dict(x=-98.0, z=248.0), inventory={}),
            places=dict(buildings=[portal]),
            recipes={},
            enemies=[],
            perception=dict(
                cells=coastal_cells + portal_cells,
                pois=[
                    dict(prefab="multiplayer_portal", x=-222.0, z=202.0),
                    dict(prefab="wormhole", x=-228.0, z=184.0),
                ],
                hazards=[],
            ),
        )
        ev = evaluate_camp_site(o, portal=portal)
        self.assertFalse(ev["当前位置适合安家"])
        self.assertTrue(any("贴海空地不足" in r for r in ev["避雷原因"]))
        self.assertIn("备选点", ev)
        self.assertEqual(ev["备选点"]["坐标"], [-222.0, 202.0])

        # base_plan exposes 选址评估 before any permanent anchor is built
        pre_plan = base_plan(o, {}, [], portal)
        self.assertIn("选址评估", pre_plan)
        self.assertFalse(pre_plan["选址评估"]["当前位置适合安家"])

        # Standing at open portal with nearby wormhole -> suitable & high score
        o["buddy"]["position"] = dict(x=-216.0, z=202.0)
        ev_good = evaluate_camp_site(o, portal=portal)
        self.assertTrue(ev_good["当前位置适合安家"])
        self.assertIn("开阔陆地", ev_good["加分项"])
        self.assertIn("近虫洞枢纽", ev_good["加分项"])

        # Spiderden or frog pond too close -> unsuitable
        o["perception"]["pois"].append(dict(prefab="spiderden", x=-205.0, z=202.0))
        ev_spider = evaluate_camp_site(o, portal=portal)
        self.assertFalse(ev_spider["当前位置适合安家"])
        self.assertIn("附近有蜘蛛巢", ev_spider["避雷原因"])

        # Day 3+ includes anti-procrastination guidance
        o["world"]["day"] = 3
        ev_day3 = evaluate_camp_site(o, portal=portal)
        self.assertIn("第3天起", ev_day3["建议"])

    def test_home_full_pack_stashes_by_keep_priority_including_mod_items_gear_and_food(self):
        sk = test_solo_kitchen.SoloKitchen()
        sk.setUp()
        sk.b["position"] = dict(x=0, z=0)
        sk.b["hunger"] = 135
        sk.b["free_slots"] = 0
        sk.o["capabilities"].append("drop_item_stack")
        # Pack full with arbitrary/late-game item, spare gear, extra torch, and surplus food
        sk.bag.update(bluegem=2, shovel=1, torch=2, seeds=4, abigail_flower=1)
        sk.o["foods"] = [dict(prefab="seeds", count=4, hunger_delta=4.7, health_delta=0, sanity_delta=0)]
        sync_household(sk.f.rows, 100)

        # Tier 0: arbitrary/late-game item (bluegem) dropped first — no hardcoded drop list needed!
        step1 = sk.plan()
        self.assertEqual(step1, dict(type="drop_item_stack", prefab="bluegem", whole_stack=True))

        # Tier 1: spare gear (shovel / extra torch) dropped next while keeping >=1 torch & abigail_flower
        sk.bag.pop("bluegem")
        step2 = sk.plan()
        self.assertEqual(step2["type"], "drop_item_stack")
        self.assertIn(step2["prefab"], ("shovel", "torch"))
        self.assertEqual(step2["count"], 1)

        # Remove spare gear -> Tier 2: surplus food dropped cleanly when fed at home
        sk.bag.pop("shovel")
        sk.bag["torch"] = 1
        step3 = sk.plan()
        self.assertEqual(step3, dict(type="drop_item_stack", prefab="seeds", whole_stack=True))

        # Soul item (abigail_flower) and last torch are NEVER dropped
        sk.bag.pop("seeds")
        sk.o["foods"] = []
        step4 = sk.plan()
        self.assertNotEqual((step4 or {}).get("type"), "drop_item_stack")

    def test_cookpot_unblocked_for_sparse_trees_passive_frog_and_precut_stone(self):
        from team_capabilities.camp.buddy_production_shift import isolated_tree
        sk = test_solo_kitchen.SoloKitchen()
        sk.setUp()
        # 1. Pre-cut cutstone at home when >= 9 rocks on hand and pack is getting tight (<=2 free slots)
        sk.b["position"] = dict(x=0, z=0)
        sk.b["free_slots"] = 2
        sk.bag.update(rocks=9)
        sync_household(sk.f.rows, 100)
        step = sk.plan()
        self.assertEqual(step["recipe_id"], "cutstone")

        # 2. isolated_tree allows deciduoustree/evergreen_sparse and ignores passive non-chasing frog
        sk.b["position"] = dict(x=75, z=0)
        sk.bag.update(axe=1)
        sk.o["equipment"].append(dict(prefab="axe", guid=5, usable=True, tools=["CHOP"]))
        sk.o["enemies"] = [dict(prefab="frog", distance=6.0, hostile=False, targeting_buddy=False)]
        sk.o["camp_work"] = dict(
            available=True, charcoal_scan_radius=8,
            trees=[dict(x=81, z=0, distance=6, status="ignitable", prefab="deciduoustree", guid=250)],
        )
        sync_household(sk.f.rows, 100)
        tree_step = isolated_tree(sk.f.row, solo=True)
        self.assertEqual(tree_step, dict(type="ignite_tree", tree_guid=250))


if __name__ == "__main__":
    unittest.main()
