import unittest
from unittest.mock import Mock

from executor.rabbit_trail import RabbitTrail


class RabbitTrailTest(unittest.TestCase):
    def setUp(self):
        self.trail = RabbitTrail()
        self.search = Mock()
        self.search.shore_check.return_value = False
        self.search.select_waypoint.return_value = dict(x=10,z=0,id="p1")
        self.item = dict(guid=88,x=0,z=0,ready=False,since=100)
        self.o = dict(sampled_at=101, world=dict(world_id="a",phase="dusk",seconds_until_next_phase=72),
                      buddy=dict(guid=76,position=dict(x=1,z=0),free_slots=1,hunger=84,hunger_max=150,health=150),
                      capabilities=["search","check_rabbit_trap"], camp_work=dict(rabbit_traps=[self.item]))

    def step(self, now, board=None, session="a"):
        self.o["sampled_at"] = now
        self.trail.observe(self.o, session)
        return self.trail.step(self.o, board or {}, self.search)

    def test_leave_then_check_only_when_caught(self):
        self.assertIsNone(self.step(100))
        self.o["camp_work"]["rabbit_traps"]=[]
        self.o["buddy"]["position"]["x"]=22
        self.assertIsNone(self.step(135))
        self.assertIsNone(self.step(150, dict(tasks=[dict(status="ready")])))
        self.assertEqual(self.step(152)[0],"search")
        self.search.select_waypoint.assert_called_once_with(0,0,self.o,connected_only=True)
        self.o["buddy"]["position"]["x"]=10
        self.o["camp_work"]["rabbit_traps"]=[self.item]
        self.assertIsNone(self.step(158))
        self.item["ready"]=True
        self.assertEqual(self.step(160),("check_rabbit_trap",dict(target_guid=88)))
        self.assertIsNone(self.step(161))

    def test_actor_checks_without_replacing_board(self):
        import asyncio
        from executor.team_runner import ActorRunner
        from executor.companion_search import ResourceSearch
        runner = ActorRunner(None,None,execute=True,buddy_id="buddy1",external_board=True)
        self.addCleanup(runner.executor.shutdown,wait=False)
        self.o.update(bound=True, nearby=[], version=1)
        self.o["buddy"].update(inventory={},sanity=150,sanity_max=200)
        self.item["ready"]=True
        runner.basis=("local",None,1,True,"自主生存")
        runner.trace=Mock()
        runner.plan = dict(tasks=[dict(id="go",status="done",target=dict(type="move_to",x=1,z=0))])
        original = runner.plan
        runner.tasks=Mock()
        runner.tasks.search=ResourceSearch()
        runner.tasks.view.return_value=runner.plan
        runner.tasks.next_return_alert.return_value=None
        control=dict(mode="autonomous",revision=1,enabled=True,goal="自主生存")
        state=dict(ready=True,control=control,companion=self.o)
        calls=[]
        async def rpc(name,**args):
            if name=="buddy_observe":
                return dict(session_id="local",observation_id="fresh",state=state)
            if name=="buddy_result":
                return dict(status="completed",reason="rabbit_trap_checked")
            calls.append(args)
            return dict(id="check")
        runner.rpc=rpc
        asyncio.run(runner.cycle())
        self.assertEqual(calls,[dict(op="check_rabbit_trap",observation_id="fresh",args=dict(target_guid=88))])
        asyncio.run(runner.cycle())
        self.assertIsNone(runner.active)
        self.assertIs(runner.plan,original)
        runner.tasks.on_result.assert_not_called()

    def hunter(self):
        self.o.update(bound=True)
        self.o["world"].update(phase="day", season="autumn")
        self.o["capabilities"] += ["deploy_structure_item", "move"]
        self.o["buddy"].update(prefab="wathgrithr", health_max=200, hunger=32, hunger_max=120,
            sanity=27, sanity_max=120, free_slots=0, inventory={"trap":1, "torch":1,
            **{f"spare{i}":1 for i in range(13)}})
        self.o["camp_work"].update(rabbit_holes=[dict(guid=26,x=6,z=0)],rabbit_traps=[])
        self.trail.observe(self.o, "current")
        return dict(tasks=[dict(id="scout", status="in_progress",
                        target=dict(type="explore", cells=4, stop_on_products=["smallmeat","meat"]))])

    def test_set_from_full_pack_and_collect_visible_catch_when_hungry(self):
        board = self.hunter()
        self.assertEqual(self.trail.opportunity(self.o, board, self.search),
                         ("deploy_structure_item", dict(prefab="trap", x=6, z=0)))
        self.assertIsNone(self.trail.opportunity(self.o, board, self.search))
        self.o["sampled_at"] += 16
        self.o["buddy"].update(hunger=8, free_slots=1, inventory={"torch":1})
        self.o["camp_work"].update(rabbit_traps=[self.item],rabbit_holes=[])
        self.trail.observe(self.o, "current")
        self.assertIsNone(self.trail.opportunity(self.o, board, self.search))
        self.item["ready"] = True
        self.assertEqual(self.trail.opportunity(self.o, board, self.search),
                         ("check_rabbit_trap", dict(target_guid=88)))

    def test_hungry_gatherer_near_catch_never_stops_for_an_empty_site(self):
        board = self.hunter()
        goal = board["tasks"][0]
        goal["target"] = dict(type="inventory",prefab="cutgrass",count=4)
        self.o["buddy"]["free_slots"] = 1
        self.assertIsNone(self.trail.opportunity(self.o,board,self.search))
        self.item.update(ready=True,x=6)
        self.o["camp_work"]["rabbit_traps"] = [self.item]
        self.trail.observe(self.o,"current")
        goal["deadline"] = 120
        self.assertIsNone(self.trail.opportunity(self.o,board,self.search))
        del goal["deadline"]
        self.assertEqual(self.trail.opportunity(self.o,board,self.search),
                         ("check_rabbit_trap",dict(target_guid=88)))

    def test_day9_catch_three_seconds_after_placement_before_leaving_vision(self):
        board = self.hunter()
        self.assertEqual(self.trail.opportunity(self.o, board, self.search)[0], "deploy_structure_item")
        self.o["sampled_at"] += 3
        self.trail.observe(self.o, "current")
        self.assertIsNone(self.trail.opportunity(self.o, board, self.search))
        self.o["buddy"].update(position=dict(x=16,z=0), free_slots=1, inventory={"torch":1})
        self.item.update(ready=True, x=6, since=101)
        self.o["camp_work"].update(rabbit_traps=[self.item], rabbit_holes=[])
        self.trail.observe(self.o, "current")
        self.o["escape"] = True
        self.assertIsNone(self.trail.opportunity(self.o, board, self.search))
        self.o["escape"] = False
        self.assertEqual(self.trail.opportunity(self.o, board, self.search),
                         ("check_rabbit_trap", dict(target_guid=88)))
        self.assertIsNone(self.trail.opportunity(self.o, board, self.search))
        self.o["sampled_at"] = 105
        self.o["camp_work"].update(rabbit_traps=[], rabbit_holes=[dict(guid=27,x=18,z=0)])
        self.o["buddy"]["inventory"]["trap"] = 1
        self.trail.observe(self.o, "reloaded")
        self.assertEqual(self.trail.opportunity(self.o, board, self.search)[0], "deploy_structure_item")

    def test_no_detour_for_claimed_unsafe_or_unseen_hole(self):
        from copy import deepcopy
        board = self.hunter()
        for change in (dict(escape=True), dict(is_self=True), dict(_team_claimed_guids=[26]),
                       dict(perception=dict(hazards=[dict(prefab="spider")])),
                       dict(nearby=[dict(can_take=True, product="meat")]),
                       dict(camp_work={}), dict(enemies=[dict(hostile=True)])):
            self.assertIsNone(self.trail.opportunity(dict(self.o, **change), board, self.search))
        for part, values in (("buddy", dict(hunger=8)), ("world", dict(season="spring")),
                             ("world", dict(phase="night")), ("world", dict(seconds_until_next_phase=8))):
            copy = deepcopy(self.o)
            copy[part].update(values)
            self.assertIsNone(self.trail.opportunity(copy, board, self.search))
        for delta in (dict(occupied=True),dict(collapsed=True),dict(x=14),dict(guid=None)):
            copy = deepcopy(self.o)
            copy["camp_work"]["rabbit_holes"][0].update(delta)
            self.assertIsNone(self.trail.opportunity(copy, board, self.search))
        for kind in ("return_home","eat","give_buddy","attack","stay"):
            tasks = dict(tasks=[dict(status="ready",target=dict(type=kind))])
            self.assertIsNone(self.trail.opportunity(self.o, tasks, self.search))
        self.search.shore_check.return_value = True
        self.assertIsNone(self.trail.opportunity(self.o, board, self.search))

    def test_trio_search_leg_uses_current_hole_without_replacing_plan(self):
        import asyncio
        from executor.team_runner import ActorRunner
        from executor.companion_search import ResourceSearch
        plan = self.hunter()
        runner = ActorRunner(None,None,execute=True,buddy_id="buddy4",external_board=True,
            team_positions_provider=lambda: dict.fromkeys(("buddy1","buddy2","buddy4"), {}))
        self.addCleanup(runner.executor.shutdown,wait=False)
        self.o.update(nearby=[],version=1)
        runner.basis=("local",None,1,True,"自主生存")
        runner.trace=Mock()
        runner.plan=plan
        runner.tasks=Mock()
        runner.tasks.search=ResourceSearch()
        runner.tasks.view.return_value=plan
        runner.tasks.next_return_alert.return_value=None
        control=dict(mode="autonomous",revision=1,enabled=True,goal="自主生存")
        state=dict(ready=True,control=control,companion=self.o)
        calls=[]
        async def rpc(name,**args):
            if name=="buddy_observe":
                return dict(session_id="local",observation_id="fresh",state=state)
            if name=="buddy_result":
                return dict(status="completed",reason="rabbit_trap_set")
            calls.append(args)
            return dict(id="set")
        runner.rpc=rpc
        asyncio.run(runner.cycle())
        self.assertEqual(calls,[dict(op="deploy_structure_item",observation_id="fresh",
                                     args=dict(prefab="trap",x=6,z=0))])
        asyncio.run(runner.cycle())
        self.assertIsNone(runner.active)
        self.assertIs(runner.plan,plan)
        runner.tasks.on_result.assert_not_called()

    def test_skip_threats_full_bag_night_and_reload(self):
        self.item["ready"]=True
        self.o["escape"]=True
        self.assertIsNone(self.step(110))
        self.o["escape"]=False
        self.o["buddy"]["free_slots"]=0
        self.assertIsNone(self.step(113))
        self.o["buddy"]["free_slots"]=1
        self.o["world"]["phase"]="night"
        self.assertIsNone(self.step(175))
        self.o["world"]["phase"]="day"
        self.o["camp_work"]["rabbit_traps"]=[]
        self.o["buddy"]["position"]["x"]=22
        self.assertIsNone(self.step(180,session="b"))
        self.assertFalse(self.trail.sites)
