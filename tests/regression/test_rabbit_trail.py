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
