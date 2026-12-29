import unittest

from team_capabilities.planning.solo_build import serving_facts


def food(key, n=1, **kw):
    return dict(prefab=key, count=n, hunger_delta=10, sanity_delta=0, health_delta=0, **kw)


class Servings(unittest.TestCase):
    def test_seeds_incoming_and_committed_food_do_not_feed_two_people(self):
        obs = dict(buddy=dict(inventory=dict(berries=4, meatballs=1, seeds=3, potato_seeds=1)),
                   foods=[food("berries", 4), food("meatballs"), food("seeds", 3), food("potato_seeds")])
        tasks = [dict(target=dict(type="give_buddy", prefab="meatballs", count=1)),
                 dict(target=dict(type="cook_meal", ingredients=["berries"] * 3 + ["meat"]))]
        before = serving_facts(obs, tasks)
        self.assertEqual(before["未分配即食"], {"berries": 1})
        self.assertEqual(before["可补饱食"], 10)
        self.assertEqual(before["另留种子"], dict(seeds=3, potato_seeds=1))
        tasks[0]["status"] = "cancelled"
        tasks[1]["meal_started"] = True
        self.assertEqual(serving_facts(obs, tasks)["可补饱食"], 50)

    def test_cap_at_inventory_and_ignore_box_stale_duplicates_and_harmful_food(self):
        obs = dict(buddy=dict(inventory=dict(meat=3, berries=2, carrot=1, garlic=1)),
                   foods=[food("meat", guid=1)] * 2 + [food("berries", 3),
                          food("meat", container_guid=7), food("carrot", freshness="spoiled"),
                          dict(food("garlic"), sanity_delta=-10)])
        self.assertEqual(serving_facts(obs)["未分配即食"], dict(meat=1, berries=2))

    def test_vitals_prefer_other_food_but_still_allow_emergency_meal(self):
        from executor.companion_tasks import CompanionTasks
        from executor.board_contract import expand_assignment, validate_plan
        from . import test_solo_quarry

        fixture = test_solo_quarry.SoloQuarry()
        fixture.setUp()
        obs = fixture.o
        obs.update(capabilities=["eat", "hunger", "give_buddy", "heal"],
                   foods=[dict(food("meatballs"), hunger_delta=62.5, health_delta=3),
                          dict(food("berries"), health_delta=1)])
        obs["buddy"].update(prefab="wendy", health=60, hunger=3, inventory=dict(meatballs=1, berries=1))
        for expected in ("berries", "meatballs"):
            for kind in ("hunger_ratio", "health_ratio"):
                ctrl = CompanionTasks()
                plan = dict(goal="分餐", tasks=[
                    dict(id="bite", priority=1, type=kind, at_least=.8),
                    dict(id="gift", priority=3, type="give_buddy", target_buddy_id="buddy2",
                         prefab="meatballs", count=1)])
                ctrl.adopt(validate_plan(expand_assignment(plan, fixture.row), fixture.row), obs)
                _, op, args = ctrl.next_action(obs)
                self.assertEqual((op, args["prefab"]), ("eat", expected))
            obs["foods"] = obs["foods"][:1]
            obs["buddy"]["inventory"].pop("berries", None)
