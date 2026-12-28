import unittest
from executor.team_runner import field_caps, wormhole_leg, local_supplies


class FieldStops(unittest.TestCase):
    def setUp(self):
        self.b = dict(prefab="wickerbottom", position=dict(x=0,z=0), health=110,health_max=125,
                      hunger=100,hunger_max=150,sanity=170,sanity_max=250,inventory={},in_light=True)
        self.portal = dict(prefab="wormhole",guid=68,x=3,z=0)
        self.o = dict(bound=True,buddy=self.b,world=dict(phase="day",seconds_until_next_phase=160),
                      perception=dict(pois=[self.portal]),capabilities=["jump_wormhole","collect","eat"],
                      equipment=[dict(prefab="torch",usable=True,equipped=True,fuel_percent=.8)])

    def test_wicker_seed_on_the_way(self):
        seed=dict(product="seeds",prefab="seeds",kind="pickup",can_take=True,guid=81,x=8,z=0,distance=8)
        self.o["nearby"]=[seed]
        board=dict(tasks=[dict(target=dict(type="explore"))])
        self.assertEqual(local_supplies(self.o,board),("collect",dict(target_guid=81)))
        self.assertIsNone(local_supplies(self.o,board,{81}))
        self.o["_team_claimed_guids"]=[81]
        self.assertIsNone(local_supplies(self.o,board))
        self.o["_team_claimed_guids"]=[]
        self.b["free_slots"]=1
        self.assertIsNone(local_supplies(self.o,board))
        self.b["free_slots"]=5
        board["tasks"][0]["deadline"]=10
        self.assertIsNone(local_supplies(self.o,board))

    def test_dusk_handoff(self):
        self.o["world"].update(phase="dusk",seconds_until_next_phase=44)
        self.o["nearby"]=[dict(product="charcoal",prefab="charcoal",kind="pickup",can_take=True,guid=72,x=6,z=0,distance=6)]
        for name in ("winona","wickerbottom","wathgrithr"):
            self.b["prefab"]=name
            self.assertEqual(local_supplies(self.o,{}),("collect",dict(target_guid=72)))
        self.o["perception"]["hazards"]=[dict(kind="fire")]
        self.assertIsNone(local_supplies(self.o,{}))
        self.o["perception"]["hazards"]=[]
        self.o["equipment"]=[]
        self.o["capabilities"]+=["craft","equip"]
        self.o["recipes"]=dict(torch=dict(supported=True,ready=True))
        self.assertEqual(local_supplies(self.o,{}),("craft",dict(recipe_id="torch")))
        self.o["equipment"]=[dict(guid=51,prefab="torch",usable=True)]
        self.o["world"]["seconds_until_next_phase"]=6
        self.assertEqual(local_supplies(self.o,{}),("equip",dict(item_guid=51)))

    def test_scout_and_shortcut(self):
        trip=dict(type="move_to",x=180,z=0)
        self.assertIsNone(wormhole_leg(self.o,trip))
        self.assertIsNone(wormhole_leg(self.o,dict(type="explore",stop_on_products=["rocks"])))
        self.assertEqual(wormhole_leg(self.o,dict(type="explore")),dict(target_guid=68))
        self.portal["exit"]=dict(x=170,z=0)
        self.assertEqual(wormhole_leg(self.o,trip),dict(target_guid=68))
        self.assertIsNone(wormhole_leg(self.o,dict(trip,x=40)))
        self.b["sanity"]=120
        self.assertIsNone(wormhole_leg(self.o,trip))

    def test_caps_only_at_right_time_with_light_and_fire(self):
        self.o["nearby"]=[dict(product="blue_cap",can_take=True,distance=3,guid=7,kind="pick")]
        self.assertIsNone(field_caps(self.o))
        self.o["world"]["phase"]="night"
        self.assertEqual(field_caps(self.o),("collect",dict(target_guid=7)))
        self.o["equipment"]=[]
        self.assertIsNone(field_caps(self.o))
        self.b["inventory"]=dict(blue_cap=1)
        self.assertIsNone(field_caps(self.o))
        self.o["refueling"]=dict(targets=[dict(lit=True,prefab="campfire",distance=2)])
        op,args=field_caps(self.o)
        self.assertEqual((op,args["prefab"],args["roast_nearby"]),("eat","blue_cap",True))
        self.b["health"]=30
        self.assertIsNone(field_caps(self.o))
