"""Replays on normal, unmodified CompanionTasks actions."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from team_capabilities.paths import PROJECT_ROOT
from . import test_gold19
from team_capabilities.expedition.buddy_gold19 import FirstGold
from team_capabilities.expedition.buddy_quarry import QuarryTrip, LABEL, MINER
from team_capabilities.execution.buddy_forage import expedition_orders, Forager
from .test_squad4_handoff_and_evening import sync_household
from executor.companion_tasks import CompanionTasks
from executor.board_contract import validate_plan


def ore(i,x=78,z=0,kind="rock2"):
    products=["rocks","goldnugget"] if kind=="rock2" else ["rocks"]
    return dict(guid=i,x=x,z=z,work="MINE",prefab=kind,products=products,remaining=6,distance=abs(x-75))


class MineTrip(unittest.TestCase):
    def setUp(self):
        f=test_gold19.Gold()
        f.setUp()
        f.pick(MINER)
        self.rows=f.rows
        self.r=self.rows[MINER]
        self.o=f.o[MINER]
        self.b=self.o["buddy"]
        self.bag=self.b["inventory"]
        self.b["position"]["x"]=75
        f.o["buddy4"]["work_targets"]=[]
        self.o["work_targets"]=[ore(1),ore(2,81),ore(3,84)]
        self.o["work_targets_complete"]=True
        self.trip=QuarryTrip()

    def run_trip(self,excluded=(),deny=()):
        sync_household(self.rows)
        return self.trip.offer(self.rows,set(excluded),{MINER:set(deny)})

    def test_first_nugget_does_not_end_trip(self):
        first=self.run_trip()
        self.assertEqual(first,dict(type="inventory",prefab="goldnugget",source_prefabs=["rock2"],count=3,allow_search=False))
        self.trip.accepted(self.r,first)
        self.bag.update(goldnugget=1,rocks=3)
        self.o["work_targets"].pop(0)
        self.assertEqual(self.run_trip()["count"],3)
        self.bag.update(goldnugget=3,rocks=9)
        self.o["work_targets"]=[ore(4,79,kind="rock1")]
        self.assertEqual(self.run_trip()["prefab"],"rocks")
        self.o["work_targets"]=[]
        self.assertEqual(self.run_trip()["type"],"return_home")

    def test_known_cluster_before_lone_rock_and_never_blind_mine(self):
        self.b["position"]["x"]=0
        self.o["work_targets"]=[]
        peer=self.rows["buddy1"]["observation"]
        peer["work_targets"]=[ore(1),ore(2,82),ore(3,83)]
        peer["buddy"]["position"]["x"]=75
        scout=self.rows["buddy4"]["observation"]
        scout["buddy"]["position"]["x"]=44
        scout["work_targets"]=[dict(ore(4,48,kind="rock1"),distance=4)]
        hint=self.run_trip()
        self.assertEqual(hint["type"],"move_to")
        self.assertGreater(hint["x"],60)
        self.b["position"]["x"]=75
        peer["work_targets"]=[]
        self.o["sampled_at"]+=1
        self.assertIsNone(self.run_trip())
        self.b["position"]["x"]=0
        self.o["sampled_at"]+=1000
        self.assertIsNone(self.run_trip())

    def test_do_not_starve_waiting_for_full_pack(self):
        first=self.run_trip()
        self.trip.accepted(self.r,first)
        self.bag.update(goldnugget=1,rocks=3)
        self.b["hunger"]=35
        self.assertIsNone(self.run_trip())
        self.b["hunger"]=130
        self.o["world"].update(phase="dusk",seconds_until_next_phase=55)
        self.assertEqual(self.run_trip()["type"],"return_home")

    def test_finish_lab_then_stockpile_and_return(self):
        self.rows["buddy2"]["observation"]["buddy"]["inventory"].update(goldnugget=1,rocks=3)
        self.bag["rocks"]=1
        self.assertEqual(self.run_trip()["type"],"return_home")
        self.o["places"]["buildings"]=[dict(prefab="researchlab",status="observed")]
        self.assertEqual(self.run_trip()["prefab"],"goldnugget")
        self.bag["rocks"]=40
        self.assertEqual(self.run_trip()["type"],"return_home")

    def test_first_delivery_and_later_loads(self):
        self.bag.update(goldnugget=1,rocks=15)
        self.assertEqual(self.run_trip()["type"],"inventory")
        self.bag["rocks"]=16
        self.assertEqual(self.run_trip()["type"],"return_home")
        self.o["places"]["buildings"]=[dict(prefab="researchlab",status="observed")]
        self.bag.update(goldnugget=7,rocks=25)
        self.assertEqual(self.run_trip()["count"],8)
        self.bag["goldnugget"]=8
        self.assertEqual(self.run_trip()["type"],"return_home")

    def test_deliver_missing_gold_while_camp_has_stone(self):
        self.rows["buddy2"]["observation"]["buddy"]["inventory"]["rocks"]=4
        self.bag.update(goldnugget=1,rocks=3)
        self.assertEqual(self.run_trip()["type"],"return_home")

    def test_continue_to_another_vein_then_broken_pick_and_world_reset(self):
        first=self.run_trip()
        self.assertIsNone(self.trip.anchor)
        self.trip.accepted(self.r,first)
        self.bag.update(goldnugget=1,rocks=3)
        self.o["work_targets"]=[]
        peer=self.rows["buddy1"]["observation"]
        peer["buddy"]["position"]["x"]=98
        peer["work_targets"]=[dict(ore(4,100),distance=2)]
        self.assertEqual(self.run_trip(),dict(type="move_to",x=94,z=0))
        self.o["equipment"][-1]["usable"]=False
        self.assertEqual(self.run_trip()["type"],"return_home")
        self.trip.observe({}, "different", 1)
        self.assertIsNone(self.trip.anchor)
        self.assertFalse(self.trip.sites)

    def test_no_phantom_or_double_expedition(self):
        self.o["work_targets"]=[dict(ore(1,400),distance=4),dict(ore(2),remaining=0)]
        self.assertIsNone(self.run_trip())
        self.assertFalse(self.trip.sites)
        self.o["work_targets"]=[ore(1),ore(2,82)]
        peer=self.rows["buddy1"]["observation"]
        peer["equipment"]=list(self.o["equipment"])
        peer["buddy"]["inventory"]["pickaxe"]=1
        sync_household(self.rows)
        client=SimpleNamespace(local_routines=True,urgent_offers={},salvage=Mock(),first_gold=FirstGold(),quarry=self.trip)
        client.salvage.update.return_value={}
        orders=expedition_orders(client,self.rows,set(),{},set())
        self.assertEqual(list(orders),[MINER])
        self.assertEqual(orders[MINER][0],LABEL)
        self.assertEqual(len(client.first_gold.marks),2)

    def test_stone_still_useful_when_team_gold_is_full(self):
        self.o["places"]["buildings"]=[dict(prefab="researchlab",status="observed")]
        self.rows["buddy2"]["observation"]["buddy"]["inventory"]["goldnugget"]=20
        target=self.run_trip()
        self.assertEqual(target["prefab"],"rocks")
        self.assertEqual(target["source_prefabs"],["rock2"])

    def test_no_replacement_of_protected_tasks_or_claims(self):
        self.assertIsNone(self.run_trip(excluded=[MINER]))
        self.assertIsNone(self.run_trip(deny=["work"]))
        self.o["_team_claimed_guids"]=[1]
        self.assertIsNone(self.run_trip())
        self.o["_team_claimed_guids"]=[]
        self.r["interaction"]["instruction"]="留守"
        self.assertIsNone(self.run_trip())
        self.r["interaction"]["instruction"]=None
        self.o["perception"]["hazards"]=[dict(prefab="tallbird",x=81,z=0)]
        self.assertIsNone(self.run_trip())

    def test_real_dispatch_and_native_steps(self):
        sync_household(self.rows)
        client=SimpleNamespace(local_routines=True,urgent_offers={},salvage=Mock(),first_gold=FirstGold(),quarry=self.trip)
        client.salvage.update.return_value={}
        offer=expedition_orders(client,self.rows,set(),{},set())[MINER]
        self.assertEqual(offer[0],LABEL)
        self.r["_offer"]=offer
        plan=Forager(MINER).patch(self.r,100)
        self.assertEqual(plan["tasks"][0]["title"],LABEL)
        runtime=CompanionTasks()
        runtime.adopt(validate_plan(plan,self.r),self.o)
        self.assertEqual(runtime.next_action(self.o)[1],"equip")
        self.o["equipment"][-1]["equipped"]=True
        self.o["equipment"][0]["equipped"]=False
        for n in range(3):
            self.bag["goldnugget"]=n
            self.assertEqual(runtime.next_action(self.o)[1:],("work",dict(target_guid=n+1,work="MINE")))
            self.o["work_targets"].pop(0)

    @patch.dict("os.environ", DST_BUDDY_CONFIG=str(PROJECT_ROOT / "team_config.example.json"))
    def test_local_board_while_planner_pending_only_commits_if_accepted(self):
        sync_household(self.rows)
        client = SimpleNamespace(
            local_routines=True, urgent_offers={}, salvage=Mock(), first_gold=FirstGold(),
            quarry=self.trip, pending=True, versions={MINER: 1}, picks={},
            rpc=AsyncMock(side_effect=[{"accepted": False}, {"accepted": True}]),
        )
        client.salvage.update.return_value = {}
        client.offers = expedition_orders(client, self.rows, set(), {}, set())
        for accepted in (False, True):
            actor = Forager(MINER)
            asyncio.run(actor.step(client, {"members": self.rows}, manager=False))
            self.assertEqual(client.rpc.await_args.args[0], "submit_task_board")
            task = client.rpc.await_args.kwargs["board"]["assignments"][MINER]["tasks"][0]
            self.assertEqual(task["title"], LABEL)
            self.assertEqual(self.trip.anchor is not None, accepted)
            self.assertEqual(MINER not in client.versions, accepted)
