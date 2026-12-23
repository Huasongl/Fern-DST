import unittest
from . import test_duty18 as old
from .test_squad4_handoff_and_evening import sync_household
from team_capabilities.expedition.buddy_gold19 import FirstGold
from team_capabilities.execution.buddy_forage import Forager

class Gold(unittest.TestCase):
    def setUp(self):
        t=old.Duty(); t.setUp()
        self.rows=t.rows
        self.o=t.obs
        self.g=FirstGold()
        for o in self.o.values():
            o['buddy']['position'].update(x=0,z=0)
            o['sampled_at']=140
            o['nearby']=[]
        self.vein=dict(x=79,z=0,work="MINE",prefab="rock2",products=['goldnugget'],guid=300,distance=4)
        self.o['buddy4']['work_targets']=[self.vein]
        self.o['buddy4']['buddy']['position']['x']=75

    def pick(self,k):
        self.o[k]['buddy']['inventory']['pickaxe']=1
        self.o[k]['equipment'].append(dict(prefab='pickaxe',usable=True,equipped=False,tools=['MINE'],guid=480))
        sync_household(self.rows)

    def test_shared_and_mine(self):
        self.pick('buddy3')
        t=self.g.update(self.rows)['buddy3']
        self.assertEqual(t,dict(type='move_to',x=73,z=0))
        self.assertEqual(self.rows['buddy3']['household']['gold_sites'][0]['x'],79)
        o=self.o['buddy3'];o['buddy']['position']['x']=75
        o['work_targets']=[self.vein]
        t=self.g.update(self.rows)['buddy3']
        self.assertEqual(t['source_prefabs'],['rock2'])
        self.assertEqual(Forager("buddy3").patch(dict(self.rows["buddy3"],_offer=("首金协作",t)),101)["tasks"][0]["target"],t)
        o['work_targets']=[]
        o['nearby']=[dict(guid=913,product='goldnugget',distance=3,kind='pickup')]
        self.assertEqual(self.g.update(self.rows)['buddy3']['prefab'],'goldnugget')

    def test_guard_local(self):
        self.pick('buddy4')
        self.assertEqual(self.g.update(self.rows)['buddy4']['prefab'],'goldnugget')
        self.o['buddy4']['enemies']=[dict(hostile=True)]
        self.assertFalse(self.g.update(self.rows))

    def test_hungry_gives_at_arm_length_only(self):
        self.pick('buddy4')
        b=self.o['buddy4']['buddy'];b.update(hunger=55,hunger_max=120)
        b['position']['x']=3.2
        self.o['buddy4']['work_targets']=[]
        self.rows['buddy4']['household']['members']['buddy4']['available']={}
        t=self.g.update(self.rows)['buddy4']
        self.assertEqual(t['target_buddy_id'],'buddy3')
        self.assertEqual(Forager("buddy4").patch(dict(self.rows["buddy4"],_offer=("首金协作",t)),100)["tasks"][0]["target"],t)
        b['position']['x']=8
        self.assertFalse(self.g.update(self.rows))
        b['position']['x']=2
        self.rows['buddy4']['household']['members']['buddy4']['reserved']={'pickaxe':1}
        self.assertFalse(self.g.update(self.rows))

    def test_world_and_orders(self):
        self.pick('buddy3')
        self.rows['buddy3']['interaction']['instruction']='hold'
        self.assertFalse(self.g.update(self.rows))
        self.assertTrue(self.g.marks)
        for o in self.o.values():
            o['work_targets']=[]
            o['world']['world_id']='another'
        self.assertFalse(self.g.update(self.rows))
        self.assertFalse(self.g.marks)

    def test_reassign(self):
        self.pick('buddy3')
        self.assertIn('buddy3',self.g.update(self.rows))
        self.o['buddy3']['buddy']['dead']=True
        self.pick('buddy1')
        self.assertIn('buddy1',self.g.update(self.rows))
