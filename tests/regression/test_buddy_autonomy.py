"""Exercise review ownership through the planning snapshot and submitted camp board."""
import asyncio
from copy import deepcopy
from pathlib import Path
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch

from mcp_agent import planning_client
from team_capabilities.execution import fern_client
from team_capabilities.runtime.buddy_config import load_config
from .test_squad4_handoff_and_evening import make_squad4, recipe, sync_household


class SnapshotClient:
    pending = None
    first_snapshot = True
    retry_at = 0

    def __init__(self, rows):
        self.rows = rows
        self.handled, self.finished, self.versions = {}, {}, {}
        self.blocked_until = {}
        self.submitted = {}

    def marker(self, row):
        return row["intent_version"], row["version"]

    async def rpc(self, name, **kwargs):
        if name == "get_planning_state":
            return dict(members=self.rows)
        if name == "submit_task_board":
            self.submitted.update(kwargs["board"]["assignments"])
            return dict(accepted=True)
        raise AssertionError(name)


class BlockedReview(IsolatedAsyncioTestCase):
    async def test_immediately_reblocked_board_retries_once_after_cooldown(self):
        row = make_squad4()["buddy1"]
        task = dict(id="rocks", status="blocked", blocked_reason="no_safe_unsearched_frontier",
                    target=dict(type="inventory", prefab="rocks"))
        row.update(version="v1", intent_version=1, review_reason="search_or_prerequisite_blocked",
                   current_task_board=dict(tasks=[task]))
        board = dict(kind="task_board", tasks=[dict(id="froglegs", target=dict(type="inventory", prefab="froglegs"))])

        async def rpc(name, **kwargs):
            if name == "get_planning_state":
                return dict(members={"buddy1": deepcopy(row)})
            self.assertEqual(name, "submit_task_board")
            submitted = kwargs["board"]["assignments"]["buddy1"]["tasks"][0]
            row.update(version="v2", current_task_board=dict(tasks=[dict(task, **submitted)]))
            return dict(versions={"buddy1": "v2"})

        cfg = load_config(Path(__file__).resolve().parents[2]/"team_config.example.json")
        clock = Mock()
        clock.monotonic.return_value = 100
        base = planning_client.PlanningClient
        with (patch.object(planning_client, "time", clock), patch.object(fern_client, "time", clock),
              patch.object(planning_client, "AgentMemoryStore"), patch.object(planning_client, "ContextHarness"),
              patch.object(base, "rpc", side_effect=rpc),
              patch.object(fern_client, "load_config", return_value=cfg),
              patch.object(fern_client, "buddy_slots", return_value=["buddy1"]),
              patch.object(fern_client.work, "buddy_slots", return_value=["buddy1"])):
            client = fern_client.with_foraging(base)(None)
            client.roles.take = AsyncMock(return_value=set())
            client.plan = Mock(return_value=("", "", {"buddy1": board}))
            # Local work claims every tick unless the review explicitly reserves Wendy.
            client.forager.step = AsyncMock(return_value=True)
            await client.cycle()
            await client.pending
            clock.monotonic.return_value = 102
            await client.cycle()
            self.assertEqual(client.handled["buddy1"], client.marker(row))
            self.assertEqual(client.blocked_until.get("buddy1"), 117)
            self.assertEqual(client.review_after["buddy1"], (1, 140))
            for now in (116, 117, 139):
                clock.monotonic.return_value = now
                await client.cycle()
                self.assertIsNone(client.pending)
            clock.monotonic.return_value = 140
            await client.cycle()
            self.assertIsNotNone(client.pending)
            self.assertNotIn("buddy1", client.blocked_until)
            await client.pending
            await client.cycle()
            await client.cycle()
            self.assertEqual(client.plan.call_count, 2)
            self.assertEqual(client.blocked_until["buddy1"], 155)

            # Without local work, the base planner can retry at 15 seconds.
            client.forager.step.return_value = False
            clock.monotonic.return_value = 154
            await client.cycle()
            self.assertIsNone(client.pending)
            clock.monotonic.return_value = 155
            await client.cycle()
            await client.pending
            self.assertEqual(client.plan.call_count, 3)
            client.close()


class ReviewHandoffs(TestCase):
    def setUp(self):
        self.rows = make_squad4()
        for slot,row in self.rows.items():
            row.update(version="v1",intent_version=1,review_reason="autonomous_waiting")
            o=row["observation"]
            o["world"].update(day=4,phase="day",seconds_until_next_phase=235)
            o["buddy"].update(guid=int(slot[-1]),inventory=dict(torch=1),in_light=True)
            o["capabilities"]+=["move","eat","equip"]
        self.wendy=self.rows["buddy1"]["observation"]["buddy"]
        self.wendy.update(hunger=110,position=dict(x=1,z=0),inventory=dict(torch=1,drumstick=2))
        self.guard=self.rows["buddy4"]
        self.guard["observation"]["buddy"].update(hunger=24,hunger_max=120,position=dict(x=4,z=0))

    def snapshot(self, *, answer=False, cooling=False):
        cfg=load_config(Path(__file__).resolve().parents[2]/"team_config.example.json")
        sync_household(self.rows)
        with patch.object(fern_client,"load_config",return_value=cfg), \
                patch.object(fern_client,"buddy_slots",return_value=list(self.rows)), \
                patch.object(fern_client.work,"buddy_slots",return_value=list(self.rows)):
            client=fern_client.with_foraging(SnapshotClient)(self.rows)
            client.roles.take=AsyncMock(return_value=set())
            if answer:
                client.pending=Mock()
                client.pending.done.return_value=True
                client.pending.cancelled.return_value=False
                client.versions={k:"v1" for k in self.rows}
            if cooling:
                client.local_actors["buddy1"].cooldown=float("inf")
            asyncio.run(client.rpc("get_planning_state"))
        return {k:b["tasks"][0]["target"] for k,b in client.submitted.items()}

    def test_day_give_precedes_mining_without_blocked_diner(self):
        self.guard["review_reason"]="all_tasks_completed"
        self.wendy["inventory"].update(pickaxe=1,rocks=3)
        o=self.rows["buddy1"]["observation"]
        o["equipment"]=[dict(prefab="pickaxe",usable=True,tools=["MINE"])]
        o["capabilities"]+=["work","search"]
        self.assertEqual(self.snapshot()["buddy1"],dict(type="give_buddy",prefab="drumstick",
                                                        count=1,target_buddy_id="buddy4"))
        self.assertFalse(self.guard["ready"])
        self.assertTrue(self.rows["buddy2"]["ready"])

    def test_dusk_blocked_diner_gets_meat_during_donor_review(self):
        for row in self.rows.values():
            row["observation"]["world"].update(phase="dusk",seconds_until_next_phase=45)
        self.guard.update(review_reason="search_or_prerequisite_blocked")
        self.guard["current_task_board"]["tasks"]=[dict(id="d4_camp_emergency_meal",status="blocked",
                                                       target=dict(type="hunger_ratio"))]
        self.assertEqual(self.snapshot()["buddy1"]["target_buddy_id"],"buddy4")
        self.assertFalse(self.rows["buddy1"]["ready"])

    def test_dawn_axe_twigs_can_use_both_reviewers(self):
        self.guard["observation"]["buddy"]["hunger"]=100
        self.wendy["inventory"]=dict(torch=1,twigs=26)
        miner=self.rows["buddy3"]["observation"]
        miner["buddy"].update(hunger=57,inventory=dict(torch=1,flint=4,log=11))
        miner["recipes"]["axe"]=recipe("axe",dict(twigs=1,flint=1))
        self.rows["buddy1"]["review_reason"]="search_or_prerequisite_blocked"
        self.assertEqual(self.snapshot()["buddy1"],dict(type="give_buddy",prefab="twigs",
                                                        count=3,target_buddy_id="buddy3"))
        self.assertFalse(self.rows["buddy3"]["ready"])

    def test_night_requires_live_light_at_both_ends_without_torches(self):
        for row in self.rows.values():
            o=row["observation"]
            o["world"].update(phase="night",seconds_until_next_phase=40)
            o["buddy"]["inventory"].pop("torch")
            o["equipment"]=[]
            o["places"]["buildings"]=[dict(id="building:42",prefab="campfire",status="observed",x=2,z=5)]
            o["refueling"]=dict(targets=[dict(building_id="building:42",prefab="campfire",lit=True,distance=5.4)])
        self.guard["current_task_board"]["tasks"]=[dict(id="d4_camp_emergency_meal",status="blocked",
                                                       target=dict(type="hunger_ratio"))]
        fire=self.rows["buddy1"]["observation"]["refueling"]["targets"][0]
        fire["lit"]=False
        self.assertNotIn("buddy1",self.snapshot())
        for row in self.rows.values():
            row["ready"]=True
        fire["lit"]=True
        self.assertEqual(self.snapshot()["buddy1"]["target_buddy_id"],"buddy4")

    def test_optional_meal_leaves_both_reviews_ready(self):
        self.guard["observation"]["buddy"]["hunger"]=40
        self.assertEqual(self.snapshot(),{})
        self.assertTrue(all(r["ready"] for r in self.rows.values()))

    def test_ready_model_answer_keeps_donor(self):
        self.assertNotIn("buddy1",self.snapshot(answer=True))
        self.assertTrue(self.rows["buddy1"]["ready"])

    def test_review_never_bypasses_donor_cooldown(self):
        self.assertNotIn("buddy1",self.snapshot(cooling=True))
        self.assertTrue(self.rows["buddy1"]["ready"])

    def test_player_instruction_keeps_donor(self):
        self.rows["buddy1"]["interaction"]["instruction"]="留在原地"
        self.assertNotIn("buddy1",self.snapshot())
        self.assertTrue(self.rows["buddy1"]["ready"])
