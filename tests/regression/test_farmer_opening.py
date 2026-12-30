"""Replay the first autumn plot through the four-buddy camp dispatcher."""
import unittest

from executor.companion_tasks import validate_target
from team_capabilities.camp.buddy_camp_dispatch import CampDispatch
from team_capabilities.perception.buddy_goal_memory import COST as LAB_COST
from team_capabilities.perception.buddy_household import KEEP
from team_capabilities.runtime.buddy_config import for_roster, load_config, restricted_actions_for
from .test_production_rules import recipe
from .test_squad4_handoff_and_evening import ROOT, make_squad4, sync_household


class FarmerOpening(unittest.TestCase):
    def setUp(self):
        self.rows = make_squad4()
        for i, row in enumerate(self.rows.values(), 1):
            obs = row["observation"]
            obs.update(host_manager=i == 2, owner=dict(guid=22), foods=[])
            obs["buddy"].update(guid=20+i, hunger=75, hunger_max=150)
            obs["capabilities"] += ["farm_plot", "equip", "use_inventory_item", "cook_meal"]
        self.row = self.rows["buddy2"]
        self.obs = self.row["observation"]
        self.bag = self.obs["buddy"]["inventory"]
        self.bag["seeds"] = 6
        self.farm = self.obs["farm"]
        self.farm.update(fields=0, has_field=False, plowing=False, plants=0, options=[])
        self.costs = dict(boards=dict(log=4), rope=dict(cutgrass=3),
                          farm_plow_item=dict(boards=3, rope=2, flint=2),
                          farm_hoe=dict(twigs=2, flint=2))
        self.cfg = for_roster(load_config(ROOT / "team_config.example.json"), self.rows)
        self.limits = {s: restricted_actions_for(s, self.cfg) for s in self.rows}
        self.dispatch = CampDispatch()
        self.day(1)

    def test_old_mounds_need_shovel_then_till_even_without_seeds(self):
        from team_capabilities.food.buddy_fields import field_plan
        self.farm.update(fields=1,empty_mounds=3,grid=[dict(phase="level")],need_shovel=True)
        self.obs["equipment"]=[dict(prefab="shovel",guid=98,usable=True,equipped=False)]
        self.assertEqual(field_plan(self.obs,{})["下一步"],dict(type="equip",prefab="shovel"))
        self.farm.update(need_shovel=False,options=[dict(action="farm_level",id="level_314")])
        target=field_plan(self.obs,{})["下一步"]
        self.assertEqual(target,dict(type="farm_plot",plot_id="level_314"))
        validate_target(target)
        self.bag.pop("seeds")
        self.farm.update(grid=[dict(phase="till",aligned=3)],options=[dict(action="farm_till",id="till_13_13")])
        self.assertEqual(field_plan(self.obs,{})["下一步"]["plot_id"],"till_13_13")

    def day(self, day):
        self.now = day * 480
        for row in self.rows.values():
            row["observation"]["world"].update(day=day, remaining_days_in_season=20-day)

    def accept(self, **expected):
        self.now += 5
        for name, cost in self.costs.items():
            ready = all(self.bag.get(k, 0) >= n for k, n in cost.items())
            self.obs["recipes"][name] = dict(recipe(name, cost, ready=ready), known=True)
        hh = sync_household(self.rows, self.now)
        self.assertEqual(hh["alerts"]["buddy2"], "先解决口粮")
        orders = self.dispatch.plan(self.rows, self.now, self.limits, cfg=self.cfg)
        self.assertIn("buddy2", orders, (expected, self.bag))
        task = self.dispatch.board("buddy2", self.row)["tasks"][0]
        target = task["target"]
        validate_target(target)
        self.assertEqual({k: target.get(k) for k in expected}, expected)
        self.dispatch.accepted("buddy2", self.row, task, self.now)

    def collect(self, product, units):
        for _ in range(units):
            guid = self.now + 1000
            self.obs["nearby"] = [dict(prefab=product, product=product, kind="pickup", guid=guid,
                                       x=3, z=0, distance=3, can_take=True)]
            count = self.bag.get(product, 0) + 1
            self.accept(type="inventory", prefab=product, pickup_guid=guid, count=count, allow_search=False)
            self.bag[product] = count
            self.obs["nearby"] = []

    def craft(self, product):
        count = self.bag.get(product, 0) + 1
        self.accept(type="inventory", recipe_id=product, count=count)
        for k, n in self.costs[product].items():
            self.bag[k] -= n
            self.assertGreaterEqual(self.bag[k], KEEP.get(k, 0) + LAB_COST.get(k, 0))
        self.bag[product] = count

    def test_plow_at_forty_percent_with_only_seeds_and_drill(self):
        self.day(4)
        self.obs["buddy"]["hunger"] = 60
        self.bag["farm_plow_item"] = 1
        self.farm["options"] = [dict(id="plow_6_2", action="farm_plow", x=6, z=2)]
        self.accept(type="farm_plot", plot_id="plow_6_2")

    def test_half_hunger_seeds_only_to_first_sowing(self):
        self.collect("flint", 2)
        self.collect("log", 12 + KEEP["log"] + LAB_COST["log"])
        self.collect("cutgrass", 6 + KEEP["cutgrass"])
        self.day(2)
        for product in ("boards", "boards", "boards", "rope", "rope", "farm_plow_item"):
            self.craft(product)
        self.farm["options"] = [dict(id="plow_6_2", action="farm_plow", x=6, z=2)]
        self.accept(type="farm_plot", plot_id="plow_6_2")
        self.bag.pop("farm_plow_item")

        self.day(3)
        self.farm.update(fields=1, has_field=True, empty_mounds=0, options=[])
        self.collect("flint", 2)
        self.collect("twigs", 2 + KEEP["twigs"])
        self.craft("farm_hoe")
        self.obs["equipment"] = [dict(prefab="farm_hoe", guid=99, usable=True, equipped=False)]
        self.accept(type="equip", prefab="farm_hoe")
        self.obs["equipment"][0]["equipped"] = True
        for n in range(9):
            key = f"till_{60+13*(n%3-1)}_{20+13*(n//3-1)}"
            self.farm.update(hoe_equipped=True, empty_mounds=n,grid=[dict(phase="till",aligned=n)],
                             options=[dict(id=key, action="farm_till", x=6+1.3*(n%3-1),z=2+1.3*(n//3-1))])
            self.accept(type="farm_plot", plot_id=key)
        self.farm.update(empty_mounds=9, grid=[dict(phase="ready",aligned=9)],
                         options=[dict(id="sow_3_seeds", action="farm_sow", seed="seeds")])
        self.accept(type="farm_plot", plot_id="sow_3_seeds")
