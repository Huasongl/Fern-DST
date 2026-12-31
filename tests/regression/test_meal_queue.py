"""A meal may need a slot while six autonomous goals are still on the board."""
from copy import deepcopy
import unittest

from executor.board_contract import validate_plan
from executor.priority_board import merge_goals
from team_capabilities.execution.buddy_forage import _validate_patch, Forager


def task(key, kind, prefab=None, dep=None, status="blocked", **extra):
    target = {"type": kind}
    if prefab:
        target.update(prefab=prefab, count=1)
    if kind == "move_to":
        target.update(x=20 if key=="field" else 30, z=5, arrival_radius=4)
    return dict(id=key, title=key, priority=1, focus=False, target=target,
                depends_on=[dep] if dep else [], status=status, **extra)


def route(key, item):
    return [task(key, "move_to", blocked_reason="distant_move_to_unreachable"),
            task(key+"_get", "inventory", item, key),
            task(key+"_bite", "eat", item, key+"_get")]


def scenario():
    tasks = route("field", "carrot") + route("hunt", "meat")
    return dict(ready=True, version=2, intent_version=1,
                interaction=dict(enabled=True, mode="autonomous", goal="建家过冬"),
                observation=dict(bound=True, world=dict(day=6, phase="day", seconds_until_next_phase=110),
                                 buddy=dict(prefab="wendy", guid=2, hunger=21, hunger_max=150,
                                            sanity=200, sanity_max=200, health=150, health_max=150,
                                            position=dict(x=0,z=0), inventory=dict(berries=1,torch=1)),
                                 foods=[dict(prefab="berries",count=1,hunger_delta=12.5,health_delta=0,sanity_delta=0)],
                                 equipment=[dict(prefab="torch",guid=9,usable=True,fuel_percent=.9)],
                                 capabilities=["eat","collect","move","search","equip","work"],
                                 enemies=[], nearby=[], perception=dict(hazards=[], points=[])),
                current_task_board=dict(kind="task_board", day=6, execution_policy="priority_goals",
                                        goal="建家过冬", status="active", tasks=tasks))


def snack():
    return dict(goal="建家过冬", tasks=[dict(id="0_snack_test", title="自主补给", focus=True,
                                         priority=1, target=dict(type="eat",prefab="berries",count=1))],
                cancel_task_ids=[])


class MealQueueTest(unittest.TestCase):
    def test_full_unreachable_routes_admit_one_meal_and_keep_other_chain(self):
        row = scenario()
        before = deepcopy(row)
        patch = Forager("buddy1").patch(row, 100)
        self.assertEqual(patch["tasks"][0]["target"]["type"], "eat")
        self.assertEqual(len(patch["cancel_task_ids"]), 3)
        result = merge_goals(row["current_task_board"],validate_plan(patch,row))
        self.assertEqual(len(result["tasks"]),4)
        self.assertEqual(row,before)

    def test_done_ancestor_frees_space_before_canceling_any_food_route(self):
        row = scenario()
        tasks = row["current_task_board"]["tasks"]
        tasks[:3] = [task("twig","inventory","twigs",status="done"),
                     task("axe","inventory","axe","twig",status="done"),
                     task("wood","inventory","log","axe",status="ready")]
        patch = snack()
        _validate_patch(patch,row)
        result = merge_goals(row["current_task_board"],validate_plan(patch,row))
        kept = {t["id"]:t for t in result["tasks"]}
        self.assertNotIn("twig",kept)
        self.assertEqual(kept["wood"]["depends_on"],["axe"])
        self.assertIn("hunt_bite",kept)
        self.assertEqual(len(kept),6)

    def test_protected_or_viable_plans_and_non_food_do_not_get_evicted(self):
        for case in ("instruction","active","shared","viable","timed","non_food","not_hungry"):
            with self.subTest(case=case):
                row,patch = scenario(),snack()
                t = row["current_task_board"]["tasks"]
                if case=="instruction": row["interaction"]["instruction"]="等我"
                if case=="active": row["active_task_id"]="hunt"
                if case=="shared": t[2]["depends_on"].append("hunt_get")
                if case=="viable": t[0]["status"]=t[3]["status"]="ready"
                if case=="timed": t[0]["at"]=t[3]["at"]={"day":7}
                if case=="non_food": patch["tasks"][0]["target"]=dict(type="inventory",prefab="log",count=1)
                if case=="not_hungry": row["observation"]["buddy"]["hunger"]=130
                with self.assertRaisesRegex(ValueError, "maximum 6"):
                    _validate_patch(patch,row)
                self.assertEqual(patch["cancel_task_ids"],[])

    def test_full_board_does_not_reject_short_food_search(self):
        row, patch = scenario(), snack()
        patch["tasks"][0]["target"] = dict(type="explore",cells=5,stop_on_products=["berries","carrot"])
        _validate_patch(patch,row)
        self.assertEqual(len(patch["cancel_task_ids"]),3)

    def test_same_target_or_open_slot_never_prunes_the_other_route(self):
        for same in (True, False):
            row, patch = scenario(), snack()
            if same:
                patch["tasks"][0]["target"]=dict(type="inventory",prefab="carrot",count=1)
            else:
                row["current_task_board"]["tasks"].pop()
            _validate_patch(patch,row)
            self.assertEqual(patch["cancel_task_ids"],[])

    def test_no_release_of_a_done_receipt_needed_by_live_work(self):
        row = scenario()
        tasks = row["current_task_board"]["tasks"]
        tasks[:3] = [task("twig","inventory","twigs",status="done"),
                     task("axe","inventory","axe","twig",status="done"),
                     task("wood","inventory","log","axe",status="ready")]
        tasks[2]["depends_on"].append("twig")
        patch = snack()
        _validate_patch(patch,row)
        result = merge_goals(row["current_task_board"],validate_plan(patch,row))
        self.assertEqual(set(t["id"] for t in result["tasks"]), {"twig","axe","wood","0_snack_test"})
