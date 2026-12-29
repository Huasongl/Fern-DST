import unittest

from team_capabilities.planning.garden_progress import garden_review
from team_capabilities.planning.solo_build import camp_facts
from team_capabilities.food.buddy_fields import field_plan


class GrowingAndStorage(unittest.TestCase):
    def test_role_aliases_still_require_unambiguous_target(self):
        from team_capabilities.runtime.buddy_roles import mailbox_plan
        source = dict(plan=dict(tasks=[dict(type="inventory", item="seeds"),
                                      dict(type="farm_plot", option_id="tend_123")]))
        tasks = mailbox_plan(source)["tasks"]
        self.assertEqual(tasks[0], dict(type="inventory", prefab="seeds"))
        self.assertEqual(tasks[1], dict(type="farm_plot", plot_id="tend_123"))
        source["plan"]["tasks"][0]["prefab"] = "log"
        with self.assertRaises(ValueError):
            mailbox_plan(source)

    def test_verified_food_only(self):
        box = dict(prefab="zx_granary_meat", guid=42, team_granary=True,
                   items_complete=True, contents_known=True, free_slots=48,
                   items=[dict(prefab="meat", count=3), dict(prefab="meat", count=1)])
        row = dict(observation=dict(buddy={}, containers=[box], recipes={
            box["prefab"]: dict(supported=True, ready=True, ingredients=[dict(prefab="gears", count=3)])}))
        current = camp_facts(row)
        self.assertEqual(current["单件配方"][box["prefab"]]["配方"], {"gears": 3})
        self.assertEqual(current["粮仓"][0]["库存"], {"meat": 4})
        box.update(contents_known=False)
        self.assertEqual(camp_facts(row)["粮仓"][0]["库存"], "未知")
        box.update(team_granary=False)
        self.assertNotIn("粮仓", camp_facts(row))

    def test_early_seed_and_group(self):
        obs = dict(buddy=dict(prefab="wickerbottom", inventory=dict(pumpkin_seeds=2, seeds=3)),
                   world=dict(day=6, season="autumn"), capabilities=["farm_plot"],
                   farm=dict(fields=1, near_home=True, plants=4, tile=dict(family=dict(pumpkin=2)),
                             options=[dict(id=s, action="farm_sow", seed=s) for s in ("seeds", "pumpkin_seeds")],
                             giant_checks=[dict(crop="pumpkin", family=2)]))
        summary = garden_review(obs, dict(buddy=dict(inventory=dict(pumpkin_seeds=3))))
        self.assertEqual(summary["育种"]["pumpkin"]["可独立播四缺"], 2)
        self.assertEqual(summary["育种"]["pumpkin"]["已见家族达标"], 0)
        self.assertNotIn("巨大化逐株", summary["照料缺口"])
        self.assertEqual(field_plan(obs, {})["优先播种"], "pumpkin_seeds")
        obs["farm"].update(fields=2, suggested_crop="garlic", plants=19,
                           tile=dict(plants=9, counts=dict(potato=4,pumpkin=4,garlic=1)))
        obs["buddy"]["inventory"]["garlic_seeds"]=1
        obs["farm"]["options"].append(dict(action="farm_sow", id="g", seed="garlic_seeds"))
        self.assertEqual(field_plan(obs, {})["优先播种"], "garlic_seeds")
