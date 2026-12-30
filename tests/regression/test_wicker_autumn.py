import unittest
from team_capabilities.camp.buddy_warehouse import BinRefusal, check_storage, keeper_moves
from team_capabilities.planning.solo_build import serving_facts, winter_facts
from team_capabilities.survival.buddy_escape_guard import blocked_products
from team_capabilities.runtime.buddy_roles import Router


class WickerAutumn(unittest.TestCase):
    def setUp(self):
        self.o = dict(bound=True, host_manager=True, buddy_id="buddy2", owner=dict(guid=7),
                      buddy=dict(guid=7, prefab="wickerbottom", inventory=dict(beefalowool=3),
                                 position=dict(x=0,z=0), free_slots=2),
                      capabilities=["storage"],
                      farm=dict(solo_keeper=True, near_home=True, has_supplies_bin=True,
                                team_storage=True, supplies_bin=124551),
                      containers=[dict(guid=124551, contents_known=True, items_complete=True, items=[],
                                       free_slots=9, slot_count=9, prefab="treasurechest", distance=4)])
        self.row = dict(observation=self.o, interaction=dict(mode="autonomous"))

    def test_own_material_round_trip(self):
        move = dict(type="deposit", prefab="beefalowool", count=3, building_id="building:124551")
        check_storage(dict(tasks=[move]), self.row)
        with self.assertRaises(BinRefusal):
            check_storage(dict(tasks=[move,move]), self.row)
        with self.assertRaises(BinRefusal):
            check_storage(dict(tasks=[dict(move, count=4)]), self.row)
        with self.assertRaises(BinRefusal):
            check_storage(dict(tasks=[dict(move, building_id="building:5")]), self.row)
        self.o["containers"][0].update(items=[dict(prefab="beefalowool",count=3)],free_slots=8)
        self.o["buddy"]["inventory"] = {}
        check_storage(dict(tasks=[dict(move,type="withdraw")]), self.row)
        self.o["farm"]["seed_bin"]=124551
        self.assertFalse(keeper_moves(self.o))
        self.o["farm"].pop("seed_bin")
        self.o["owner"]["guid"]=8
        self.assertFalse(keeper_moves(self.o))

    def test_hunt(self):
        obs = self.o
        obs["buddy"]["position"]["z"] = 2
        obs.update(nearby=[dict(product="horn",prefab="horn",guid=42,kind="pickup",can_take=True,x=0,z=1)],
                   enemies=[],recent_hit=dict(age=8))
        zone = dict(source="live_threat",area=[0,0],expires_in_s=22,persistent=False,enemy_prefabs=["beefalo"])
        self.assertFalse(blocked_products(obs, [zone]))
        obs["recent_hit"]["age"]=1
        self.assertIn("horn",blocked_products(obs,[zone]))
        obs["recent_hit"]["age"]=7
        obs["enemies"]=[dict(prefab="beefalo",targeting_buddy=True)]
        self.assertIn("horn",blocked_products(obs,[zone]))
        obs["enemies"]=[]
        obs["nearby"][0]["reserved"]=True
        self.assertIn("horn",blocked_products(obs,[zone]))

    def test_drops_revisit(self):
        channel = Router()
        self.o.update(nearby=[dict(product="horn",guid=42,kind="pickup",x=0,z=1)])
        channel._remember_drops("buddy2",self.o,1)
        self.o.update(nearby=[])
        self.o["buddy"]["position"]["x"]=25
        channel._remember_drops("buddy2",self.o,3)
        self.assertIn(42,channel.drops["buddy2"])
        self.o["buddy"]["position"]["x"]=0
        channel._remember_drops("buddy2",self.o,5)
        self.assertFalse(channel.drops["buddy2"])

    def test_separate_freshness_horizons(self):
        obs = self.o
        obs["buddy"]["inventory"]=dict(carrot=2, berries_juicy=10, seeds=4, twigs=1)
        obs["foods"]=[dict(prefab=k, count=n, freshness="fresh",base_fresh_days=d,
                           health_delta=0,sanity_delta=0,hunger_delta=12.5)
                      for k,n,d in (("berries_juicy",10,.5),("carrot",2,2.5),("seeds",4,4))]
        facts = serving_facts(obs,[dict(target=dict(type="deposit",prefab="carrot",count=1))])
        self.assertEqual(137.5, facts["可补饱食"])
        forecast=facts["基础腐败速率估算"]
        self.assertEqual(12.5,forecast["两天后仍新鲜的饱食"])
        self.assertEqual({"berries_juicy":10},forecast["优先吃"])
        obs.update(thermal=dict(stones=[dict(durability=.19)]))
        trip=winter_facts(obs)["能否返程"]
        self.assertTrue(trip["暖石待修或替换"])
        self.assertEqual({"cutgrass":2,"twigs":1},trip["另做一支还差"])
