import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from common.gather_chain import batch, valid_batch
from executor.team_runner import ActorClient, TeamRunner, exposed_resources


def node(guid,product,x,**fields):
    return dict(guid=guid,product=product,kind="pick" if product=="cutgrass" else "pickup",
                x=x,z=0,can_take=True,**fields)


class GatherChain(unittest.TestCase):
    def setUp(self):
        self.o=dict(buddy=dict(free_slots=4,hunger=90,health=80,position=dict(x=0,z=0),inventory={"cutgrass":3}),
                    nearby=[node(1,"cutgrass",1),node(2,"cutgrass",2),node(3,"rocks",2),
                            node(4,"silk",3),node(5,"twigs",9),node(6,"torch",2),node(7,"log",2,private=True)])
        self.target=dict(type="inventory",prefab="cutgrass",count=5)

    def plan(self):
        return batch(self.o,dict(target_guid=1),exposed_resources(self.o),target=self.target)

    def test_short_pickup_beside_verified_cooker_preserves_other_hazards(self):
        o = self.o
        o["buddy"].update(position=dict(x=75.82,z=19.04),taking_fire_damage=False,overheating=False)
        meat = dict(guid=12,product="monstermeat",kind="pickup",x=74.7,z=18.44,can_take=True)
        o["nearby"] = [meat,dict(meat,guid=13,private=True),dict(meat,guid=14,kind="pick"),
                       dict(meat,guid=15,can_take=False),dict(meat,guid=16,x=85)]
        fire = dict(guid=40,prefab="campfire",kind="fire",x=77.5,z=20.5,radius=4)
        o["perception"] = dict(hazards=[fire])
        self.assertIn(12,exposed_resources(o))
        o["refueling"] = dict(available=True,targets=[dict(fire,lit=True)])
        self.assertEqual(exposed_resources(o),{13,14,15,16})
        for key in ("taking_fire_damage","overheating"):
            for value in (True,None):
                o["buddy"][key]=value
                self.assertIn(12,exposed_resources(o))
            o["buddy"][key]=False
        for hazard in (dict(fire,guid=41),dict(fire,guid=42,prefab="acorn"),
                       dict(fire,guid=43,kind="hostile",prefab="killerbee")):
            o["perception"]["hazards"]=[fire,hazard]
            self.assertIn(12,exposed_resources(o))

    def test_prioritize_goal_then_collect_other_useful_products(self):
        args=self.plan()
        self.assertEqual(args["follow_guids"],[2,3,4])
        self.assertTrue(valid_batch(self.o["nearby"],args))
        for bad in ([2,2],[1],[7],[6],[5],[True],[3,4,2,8]):
            self.assertFalse(valid_batch(self.o["nearby"],dict(args,follow_guids=bad)))
        self.target["count"]=4
        self.assertEqual(self.plan()["follow_guids"],[3,4])
        self.o["buddy"]["free_slots"]=2
        self.assertEqual(self.plan()["follow_guids"],[3])
        self.target["pickup_guid"]=1
        self.assertNotIn("follow_guids",self.plan())

    def test_hazard_night_or_full_pack(self):
        self.o["perception"]=dict(hazards=[dict(kind="hostile",x=2,z=0)])
        self.assertNotIn("follow_guids",self.plan())
        self.o.pop("perception")
        self.o["world"]=dict(phase="night")
        self.assertNotIn("follow_guids",self.plan())
        self.o.pop("world")
        self.o["buddy"]["free_slots"]=1
        self.assertNotIn("follow_guids",self.plan())

    def test_reserve_then_release_untouched_nodes(self):
        client=SimpleNamespace(call_tool=AsyncMock(return_value=SimpleNamespace(is_error=False,structured_content={"id":"job"})))
        host=TeamRunner(client)
        host.world_graph.world_id="current"
        host.world_graph.sources.update({i:dict(available=True) for i in (1,2,3,4)})
        self.assertTrue(host.claim("buddy2",3))
        actor=ActorClient(host,"buddy1")
        asyncio.run(actor.call_tool("buddy_action",dict(op="collect",args=self.plan())))
        self.assertEqual(client.call_tool.call_args.args[1]["args"]["follow_guids"],[2,4])
        host.finish_claim("buddy1","job",dict(status="completed",reason="inventory_increased",data=dict(picked=[1,4])))
        self.assertNotIn(2,host.claims)
        self.assertEqual(host.claims[3]["owner"],"buddy2")
        self.assertEqual([host.world_graph.sources[i]["available"] for i in (1,2,3,4)],[False,True,True,False])

    def test_post_work_loot_bounds(self):
        self.o["nearby"]=[node(1,"log",0),node(2,"pinecone",1),node(3,"twigs",2)]
        args=batch(self.o,dict(target_guid=1),set(),sweep=dict(left=2,seen=set(),x=0,z=0))
        self.assertEqual(args["follow_guids"],[2])
