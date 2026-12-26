"""Chester pickup should be a short native detour, not a new expedition."""
import asyncio
import unittest
from unittest.mock import Mock

from executor.companion_search import ResourceSearch
from executor.eyebone import BONE, EyeboneTrail
from executor.team_runner import ActorRunner, exposed_resources


class Eyebone(unittest.TestCase):
    def setUp(self):
        self.search = ResourceSearch()
        self.trail = EyeboneTrail()
        self.node = dict(product=BONE, prefab=BONE, guid=55, x=8, z=0, distance=8,
                         kind="pickup", can_take=True)
        self.b = dict(guid=22, prefab="wendy", position=dict(x=0,z=0), free_slots=5, health=150,
                      hunger=110,hunger_max=150,sanity=180,sanity_max=200,inventory={"twigs":4})
        self.o = dict(bound=True, buddy=self.b, capabilities=["collect","search","move"], version=1,
                      world=dict(world_id="new",day=1,season="autumn",phase="day",seconds_until_next_phase=170),
                      nearby=[self.node],resources_complete=True,perception=dict(cell_size=4,
                      radius=20,resource_radius=15, hazards=[], cells=[dict(gx=x,gz=0,land=True)
                      for x in range(-5,4)],points=[dict(id="-2:0",x=-8,z=0)]))
        self.job = dict(id="mine",status="in_progress",target=dict(type="inventory",prefab="rocks",count=6))
        self.board = dict(tasks=[self.job])

    def step(self, now=80):
        self.trail.observe(self.o, "local")
        self.search.observe(self.o)
        return self.trail.step(self.o, self.board, self.search, now, exposed_resources)

    def test_first_free_slot_and_retry_throttle(self):
        self.b["free_slots"] = 1
        self.assertEqual(self.step(), ("collect", {"target_guid":55}))
        self.assertIsNone(self.step(81))
        self.b["inventory"][BONE] = 1
        self.assertIsNone(self.step(110))
        self.assertIsNone(self.trail.mark)

    def test_full_then_return_via_land_and_reconfirm(self):
        self.node["can_take"] = False
        self.b["free_slots"] = 0
        self.assertIsNone(self.step())
        self.b.update(free_slots=1,position=dict(x=-16,z=0))
        self.o.update(nearby=[],version=2)
        op, args = self.step(90)
        self.assertEqual((op,args["products"],args["x"]), ("search",[BONE],-8))
        self.assertNotIn("target_guid",args)
        self.b.update(position=dict(x=0,z=0))
        self.o.update(nearby=[self.node],version=3)
        self.node["can_take"] = True
        self.assertEqual(self.step(96), ("collect", {"target_guid":55}))

    def test_no_chasing_missing_objects_and_no_cross_world(self):
        self.b["free_slots"] = 0
        self.step()
        self.assertTrue(self.trail.mark)
        self.o.update(nearby=[],version=2)
        self.b["free_slots"] = 2
        self.assertIsNone(self.step())
        self.assertIsNone(self.trail.mark)
        self.trail.observe(dict(self.o,nearby=[self.node]), "local")
        self.o["world"]["world_id"] = "reset"
        self.b["position"]["x"] = -16
        self.assertIsNone(self.step())
        self.assertIsNone(self.trail.mark)

    def test_yield_to_safety_claims_and_orders(self):
        for key in ("private","owner_guid","reserved","container_guid"):
            self.node[key]=1
            self.assertIsNone(self.step())
            self.assertIsNone(self.trail.mark)
            del self.node[key]
        self.o["_team_claimed_guids"]=[55]
        self.assertIsNone(self.step())
        self.o["_team_claimed_guids"]=[]
        self.o["perception"]["hazards"]=[dict(x=5,z=0,radius=3,kind="fire")]
        self.assertIsNone(self.step())
        self.o["perception"]["hazards"]=[]
        self.job["deadline"]=1000
        self.assertIsNone(self.step())
        del self.job["deadline"]
        self.board["residence_constraint"]={"radius":2}
        self.assertIsNone(self.step())
        del self.board["residence_constraint"]
        self.o["world"]["phase"]="night"
        self.assertIsNone(self.step())
        self.b["health_max"]=150
        self.o["equipment"]=[dict(prefab="torch",usable=True,equipped=True,fuel_percent=.9)]
        self.o["world"]["seconds_until_next_phase"]=30
        self.node.update(x=4,distance=4)
        self.assertEqual(self.step()[0],"collect")

    def test_search_and_axe_job_survive_native_pickup(self):
        for product in ("rocks","axe"):
            with self.subTest(product=product):
                self.b["inventory"].pop(BONE,None)
                self.job["target"]["prefab"]=product
                if product=="axe":
                    self.job["target"]["recipe_id"]="axe"
                runner=ActorRunner(None,None,execute=True,buddy_id="buddy1",external_board=True)
                self.addCleanup(runner.executor.shutdown,wait=False)
                runner.basis=("local",None,1,True,"自主生存")
                runner.trace=Mock()
                runner.plan=self.board
                runner.tasks=Mock()
                runner.tasks.search=self.search
                runner.tasks.view.return_value=self.board
                runner.tasks.next_return_alert.return_value=None
                state=dict(ready=True,control=dict(mode="autonomous",revision=1,enabled=True,goal="自主生存"),
                           companion=self.o)
                calls=[]
                async def rpc(name, **args):
                    if name=="buddy_observe":
                        return dict(session_id="local",observation_id="fresh",state=state)
                    if name=="buddy_result":
                        return dict(status="completed",reason="inventory_increased")
                    self.assertEqual(name,"buddy_action")
                    calls.append(args)
                    return dict(id="pickup")
                runner.rpc=rpc
                asyncio.run(runner.cycle())
                self.assertEqual(calls,[dict(op="collect",observation_id="fresh",args={"target_guid":55})])
                self.b["inventory"][BONE]=1
                asyncio.run(runner.cycle())
                self.assertIsNone(runner.active)
                self.assertIs(runner.plan,self.board)
                runner.tasks.on_result.assert_not_called()
                self.assertEqual(self.job["target"]["prefab"],product)
