"""The search board remains the sole owner of the destination."""
from copy import deepcopy
import unittest

from common.gather_chain import valid_batch
from executor.team_runner import trail_staples


def node(guid, product, x=2, **flags):
    return dict(guid=guid, product=product, x=x, z=0, distance=x, kind="pick", can_take=True, **flags)


class TrailStaples(unittest.TestCase):
    def setUp(self):
        self.b = dict(position=dict(x=0,z=0), free_slots=4, health=120, hunger=85, hunger_max=150,
                      sanity=110, sanity_max=150, inventory={"cutgrass":22, "twigs":24})
        self.o = dict(bound=True, buddy=self.b, capabilities=["collect"],
                      world=dict(phase="day",seconds_until_next_phase=90),
                      nearby=[node(1,"twigs"),node(2,"cutgrass",3),node(3,"berries",1),node(4,"twigs",5)])
        self.tasks = [dict(id="mine",status="in_progress",
                           target=dict(type="inventory",prefab="rocks",count=9,allow_search=True))]

    def test_same_route_and_native_batch(self):
        old = deepcopy((self.o, self.tasks))
        args = trail_staples(self.o,self.tasks,"mine")
        self.assertTrue(valid_batch(self.o["nearby"],args))
        self.assertEqual((args["target_guid"],args["follow_guids"]), (1,[2]))
        self.assertEqual(old, (self.o,self.tasks))
        self.assertIsNone(trail_staples(self.o,self.tasks,"other"))
        self.assertIsNone(trail_staples(self.o,self.tasks,"mine",{1,2}))

    def test_first_quarry_trip_adds_close_supplies_without_replacing_ore(self):
        self.b.update(prefab="wathgrithr",inventory={"twigs":1,"cutgrass":1})
        self.o["world"]["day"]=1
        self.o["nearby"]=[node(1,"twigs",6),node(2,"log",5),node(3,"flint",4),node(4,"cutgrass",8)]
        args=trail_staples(self.o,self.tasks,"mine")
        self.assertEqual(args["target_guid"],1)
        self.assertEqual(set(args["follow_guids"]),{2,3})
        self.assertTrue(valid_batch(self.o["nearby"],args))
        self.o["work_targets"]=[dict(products=["rocks"])]
        self.assertIsNone(trail_staples(self.o,self.tasks,"mine"))
        self.o["work_targets"]=[]
        self.b["inventory"].update(twigs=6,cutgrass=5,log=2,flint=4)
        self.assertIsNone(trail_staples(self.o,self.tasks,"mine"))
        self.b["inventory"].clear()
        self.o["world"]["day"]=2
        self.assertIsNone(trail_staples(self.o,self.tasks,"mine"))

    def test_yield_to_objective_and_deadline(self):
        self.o["work_targets"] = [dict(products=["rocks"])]
        self.assertIsNone(trail_staples(self.o,self.tasks,"mine"))
        self.o["work_targets"] = []
        self.tasks[0]["deadline"] = 140
        self.assertIsNone(trail_staples(self.o,self.tasks,"mine"))
        self.tasks[0].pop("deadline")
        self.tasks[0].update(status="ready",target=dict(type="explore",stop_on_products=["rocks"]))
        self.assertTrue(trail_staples(self.o,self.tasks,"mine"))
        self.o["nearby"].append(node(5,"rocks"))
        self.assertIsNone(trail_staples(self.o,self.tasks,"mine"))

    def test_safety_and_claims(self):
        for changes in (dict(escape=True), dict(enemies=[dict(targeting_buddy=True)]),
                        dict(world=dict(phase="night",seconds_until_next_phase=80)),
                        dict(perception=dict(hazards=[dict(kind="fire",x=1,z=0,radius=1)])),
                        dict(_team_claimed_products=["cutgrass"],_team_claimed_guids=[1]),
                        dict(nearby=[node(5,"twigs",reserved=True)])):
            self.assertIsNone(trail_staples(dict(self.o,**changes),self.tasks,"mine"))
        self.b["hunger"] = 70
        self.assertIsNone(trail_staples(self.o,self.tasks,"mine"))

    def test_stack_cap_and_reserve_one_slot(self):
        self.b["inventory"].update(cutgrass=40,twigs=39)
        self.o["nearby"].append(node(6,"twigs"))
        self.assertEqual(trail_staples(self.o,self.tasks,"mine"), {"target_guid":1})
        self.b["inventory"]["twigs"] = 40
        self.assertIsNone(trail_staples(self.o,self.tasks,"mine"))
        self.b.update(inventory={},free_slots=1)
        self.assertIsNone(trail_staples(self.o,self.tasks,"mine"))
        self.b.update(inventory={"twigs":10},free_slots=0)
        self.assertIsNone(trail_staples(self.o,self.tasks,"mine"))

    def test_failed_charcoal_sweep_rescans_before_queued_hunt(self):
        import asyncio
        import time
        from unittest.mock import Mock
        from executor.team_runner import ActorRunner

        runner = ActorRunner(None, None, execute=True, buddy_id="buddy1", external_board=True)
        self.addCleanup(runner.executor.shutdown, wait=False)
        control = dict(mode="autonomous", revision=1, enabled=True, goal="自主生存")
        runner.basis = ("local", None, 1, True, "自主生存")
        runner.trace = Mock()
        runner.tasks = Mock()
        runner.plan = board = dict(tasks=[dict(id="hunt",status="ready",target=dict(type="equip",prefab="spear"))])
        runner.tasks.view.return_value = board
        runner.tasks.next_return_alert.return_value = None
        self.o["world"]["world_id"] = "w"
        self.b["hunger"] = 61
        coal = dict(kind="pickup",guid=12,product="charcoal",prefab="charcoal",distance=1,x=1,z=0,can_take=True)
        self.o["nearby"] = [coal, dict(coal, guid=13, distance=2, x=2)]
        runner.sweep = dict(x=0,z=0,world="w",until=time.monotonic()+24,left=10,seen=set(),work="CHOP")
        calls = []

        async def rpc(name, **args):
            if name == "buddy_observe":
                return dict(session_id="local",observation_id="now",state=dict(ready=True,control=control,companion=self.o))
            if name == "buddy_result":
                return dict(status="failed",reason="target_unavailable")
            self.assertEqual(args["op"], "collect")
            calls.append(args["args"]["target_guid"])
            return dict(id=str(len(calls)))

        runner.rpc = rpc
        asyncio.run(runner.cycle())
        asyncio.run(runner.cycle())
        self.o["nearby"] = []
        asyncio.run(runner.cycle())
        self.o["nearby"] = [dict(coal,guid=13)]
        asyncio.run(runner.cycle())
        self.assertEqual(calls, [12,13])
        self.assertIs(runner.plan, board)
        runner.tasks.next_action.assert_not_called()
        self.assertEqual(runner.sweep["left"],8)

    def test_log_rescan_skips_lost_id_claims_and_hazards(self):
        import time
        from executor.team_runner import _next_loot, _rescan_log
        sweep = dict(x=0,z=0,until=time.monotonic()+12,left=3,seen={1},work="CHOP",
                     last_product="log",last_guid=1)
        self.o["nearby"] = [dict(kind="pickup",guid=i,product="log",distance=i,x=i,z=0,can_take=True) for i in (1,2,3)]
        self.o["_team_claimed_guids"] = [2]
        failure = dict(status="failed",reason="target_unavailable")
        self.assertFalse(_rescan_log(dict(sweep,left=0),failure,self.o))
        self.assertTrue(_rescan_log(sweep,failure,self.o))
        self.assertFalse(_rescan_log(sweep,failure,self.o))
        self.assertEqual(_next_loot(dict(self.o,escape=True),dict(sweep),{}),(None,False))
        self.assertEqual(_next_loot(self.o,sweep,{}),(3,False))
        self.assertEqual(_next_loot(dict(self.o,_unsafe_products={"log"}),sweep,{}),(None,False))

    def test_charcoal_retry_bounded_and_rechecks_safety(self):
        import time
        from executor.team_runner import _next_loot, _rescan_charcoal
        sweep = dict(x=0,z=0,until=time.monotonic()+24,left=9,seen={1},work="CHOP",
                     last_product="charcoal",last_guid=1)
        self.o["nearby"] = [dict(kind="pickup",guid=1,product="charcoal",distance=1,x=1,z=0,can_take=True)]
        failure = dict(status="failed",reason="action_timeout")
        self.assertFalse(_rescan_charcoal(sweep,dict(failure,reason="enemy_targeting")))
        self.assertFalse(_rescan_charcoal(dict(sweep,last_product="log"),failure))
        self.assertTrue(_rescan_charcoal(sweep,failure))
        self.assertEqual(_next_loot(self.o,sweep,{}),(None, True))
        self.assertEqual(_next_loot(self.o,dict(sweep),{"instruction":"stop"}),(None,False))
        self.assertEqual(_next_loot(dict(self.o,escape=True),dict(sweep),{}),(None,False))
        self.b["free_slots"] = 0
        self.assertEqual(_next_loot(self.o,dict(sweep),{}),(None,False))
        self.b["free_slots"] = 2
        self.assertEqual(_next_loot(self.o,sweep,{}),(1, False))
        self.assertEqual(_next_loot(self.o,sweep,{}),(None, False))
        self.assertTrue(_rescan_charcoal(sweep,failure))
        self.assertFalse(_rescan_charcoal(sweep,failure))

    def test_completed_search_opens_one_pick_window_and_preserves_board(self):
        import asyncio
        from unittest.mock import Mock
        from executor.team_runner import ActorRunner

        runner = ActorRunner(client=None, planner=None, execute=True, buddy_id="buddy1", external_board=True)
        self.addCleanup(runner.executor.shutdown, wait=False)
        control = dict(mode="autonomous", revision=1, enabled=True, goal="自主生存")
        state = dict(ready=True, control=control, companion=self.o)
        runner.basis = ("local", None, 1, True, "自主生存")
        runner.plan = board = dict(tasks=self.tasks)
        runner.active = ("leg", "mine", "inventory")
        runner.trace = Mock()
        runner.tasks = Mock()
        runner.tasks.view.return_value = board
        runner.tasks.next_return_alert.return_value = None
        runner.tasks.search.inflight = dict(task_id="mine")
        runner.tasks.search.last_leg_result = dict(reason="search_leg_arrived",objective="rocks")
        calls = []

        async def rpc(name, **args):
            if name == "buddy_observe":
                return dict(session_id="local", observation_id="current", state=state)
            if name == "buddy_result":
                reason = "search_leg_arrived" if args["action_id"] == "leg" else "inventory_increased"
                return dict(status="completed", reason=reason)
            self.assertEqual(name, "buddy_action")
            calls.append(args)
            return dict(id="picked")

        runner.rpc = rpc
        for _ in range(3):
            asyncio.run(runner.cycle())
        self.assertEqual([a["op"] for a in calls], ["collect"])
        self.assertEqual(calls[0]["args"]["target_guid"], 1)
        self.assertIs(runner.plan, board)
        self.assertIsNone(runner.supply_leg)
        self.assertIsNone(runner.active)
        runner.tasks.on_result.assert_called_once()
