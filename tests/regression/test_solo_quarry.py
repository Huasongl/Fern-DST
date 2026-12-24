"""One host, no invisible teammates. Exercise dispatch through the native board."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from executor.board_contract import validate_plan
from executor.companion_tasks import CompanionTasks
from team_capabilities.execution.buddy_forage import Forager, expedition_orders
from team_capabilities.expedition.buddy_gather import GatherQueue
from team_capabilities.expedition.buddy_gold19 import FirstGold
from team_capabilities.expedition.buddy_quarry import QuarryTrip, LABEL
from . import test_gold19
from .test_quarry_trip import ore
from .test_squad4_handoff_and_evening import sync_household


class SoloQuarry(unittest.TestCase):
    def setUp(self):
        fixture = test_gold19.Gold()
        fixture.setUp()
        self.row = fixture.rows["buddy1"]
        self.rows = {"buddy1": self.row}
        self.o = self.row["observation"]
        self.b = self.o["buddy"]
        self.b["prefab"] = "wendy"
        self.b["position"]["x"] = 75
        self.o.update(host_manager=True, owner=dict(guid=self.b["guid"]),
                      work_targets=[ore(1), ore(2,81), ore(3,84)], work_targets_complete=True)
        self.bag = self.b["inventory"]
        self.trip = QuarryTrip()
        self.client = SimpleNamespace(local_routines=True, urgent_offers={}, salvage=Mock(),
                                      first_gold=FirstGold(), quarries={"buddy1": self.trip},
                                      quarry=QuarryTrip(), pending=True, versions={"buddy1":1},
                                      picks={}, rpc=AsyncMock(return_value={"accepted":True}))
        self.client.salvage.update.return_value = {}

    def pick(self):
        self.bag["pickaxe"] = 1
        self.o["equipment"].append(dict(prefab="pickaxe", usable=True, equipped=False,
                                        tools=["MINE"], guid=480))

    def orders(self, blocked=(), busy=()):
        sync_household(self.rows)
        return expedition_orders(self.client, self.rows, set(), {"buddy1":set(blocked)}, set(busy))

    def test_tool_then_native_mining_while_planner_busy(self):
        self.o.setdefault("recipes", {})["pickaxe"] = dict(
            supported=True, ready=True, product="pickaxe",
            ingredients=[dict(prefab="twigs",count=2),dict(prefab="flint",count=2)])
        for product, amount in (("flint",2), ("twigs",4)):
            step = self.orders()["buddy1"][1]
            self.assertEqual((step["prefab"],step["count"]), (product,amount))
            self.trip.accepted(self.row,step)
            self.assertIsNone(self.trip.anchor)
            self.bag[product] = amount
        self.assertEqual(self.orders()["buddy1"][1]["recipe_id"], "pickaxe")
        self.pick()
        self.client.offers = self.orders()
        asyncio.run(Forager("buddy1").step(self.client, {"members":self.rows}, manager=True))
        board = self.client.rpc.await_args.kwargs["board"]["assignments"]["buddy1"]
        self.assertEqual(board["tasks"][0]["title"], LABEL)
        self.assertIsNotNone(self.trip.anchor)
        runtime = CompanionTasks()
        runtime.adopt(validate_plan(board,self.row),self.o)
        self.assertEqual(runtime.next_action(self.o)[1], "equip")
        self.o["equipment"][-1]["equipped"] = True
        self.o["equipment"][0]["equipped"] = False
        for n in range(3):
            self.bag["goldnugget"] = n
            self.assertEqual(runtime.next_action(self.o)[1:], ("work",dict(work="MINE",target_guid=n+1)))
            self.o["work_targets"].pop(0)
        self.bag.update(goldnugget=3,rocks=9,log=6)
        self.assertEqual(self.orders()["buddy1"][1]["type"], "return_home")
        self.b["position"]["x"] = 0
        self.assertFalse(self.orders())

    def test_portal_only_before_setting_home(self):
        self.pick()
        del self.o["places"]["home"]
        self.row["camp_portal"] = dict(prefab="multiplayer_portal",x=0,z=0)
        self.assertEqual(self.orders()["buddy1"][1]["prefab"], "goldnugget")
        self.o["work_targets"] = []
        self.bag.update(goldnugget=2, rocks=6, log=6)
        trip = self.orders()["buddy1"]
        self.assertEqual(trip[1], dict(type="move_to",x=0,z=0,arrival_radius=4))
        patch = Forager("buddy1").patch(dict(self.row,_offer=trip),100,manager=True)
        self.assertEqual(patch["tasks"][0]["target"], trip[1])
        self.assertFalse(self.orders(blocked=["move"]))
        # Arrival alone does not create a building. Wait for the observed recipe.
        self.b["position"]["x"] = 2
        self.o["structures"] = []
        self.o.setdefault("recipes", {})["researchlab"] = dict(
            supported=True,ready=True,placement=True,product="researchlab",
            ingredients=[dict(prefab=p,count=n) for p,n in (("log",4),("rocks",4),("goldnugget",1))])
        self.assertFalse(self.orders())
        plan = Forager("buddy1").patch(self.row,110,manager=True)
        target = plan["tasks"][0]["target"]
        self.assertEqual((target["type"],target["recipe_id"]), ("structure","researchlab"))

    def test_no_ore_in_view_uses_a_bounded_search(self):
        self.pick()
        self.o["work_targets"] = []
        trip = self.orders()["buddy1"]
        self.assertEqual(trip[1]["source_prefabs"], ["rock2"])
        self.assertTrue(trip[1]["allow_search"])
        self.trip.accepted(self.row,trip[1])
        self.assertIsNone(self.trip.anchor)
        self.assertFalse(self.orders(blocked=["search"]))
        self.o["nearby"] = [dict(guid=50,kind="pickup",product="goldnugget",distance=2,x=76,z=0)]
        self.assertEqual(self.orders()["buddy1"][1]["source_prefabs"], ["goldnugget"])

    def test_solo_does_not_grant_authority_or_ignore_danger(self):
        self.pick()
        self.assertFalse(self.orders(blocked=["work"]))
        self.assertFalse(self.orders(busy=["buddy1"]))
        self.o["host_manager"] = False
        self.assertFalse(self.orders())
        self.o["host_manager"] = True
        self.b["hunger"] = 15
        self.assertFalse(self.orders())
        self.b["hunger"] = 140
        self.o["perception"]["hazards"] = [dict(prefab="tallbird",x=80,z=0)]
        self.assertFalse(self.orders())

    def test_remember_ore_seen_before_pickaxe_then_recheck(self):
        self.o["work_targets"] = [ore(1)]
        self.orders(busy=["buddy1"])
        self.o["work_targets"] = []
        self.b["position"]["x"] = 0
        self.pick()
        step = self.orders()["buddy1"][1]
        self.assertEqual(step["type"], "move_to")
        self.b["position"]["x"] = 75
        self.o["sampled_at"] += 1
        self.orders()
        self.assertFalse(self.trip.sites)

    def test_local_kit_then_restore_bulk_after_science(self):
        self.o["work_targets"] = []
        self.o["nearby"] = [dict(guid=6,kind="pick",prefab="grass",product="cutgrass",distance=1,x=76,z=0)]
        self.bag["cutgrass"] = 1
        sync_household(self.rows)
        queue = GatherQueue()
        def offer():
            return queue.offer(self.row,"buddy1",set(),100)
        task = offer()
        self.assertEqual(task["target"]["count"], 5)
        self.assertFalse(task["target"]["allow_search"])
        self.bag["cutgrass"] = 5
        self.assertIsNone(offer())
        self.o["places"]["buildings"] = [dict(prefab="researchlab",status="observed")]
        self.assertEqual(offer()["target"]["count"], 40)
