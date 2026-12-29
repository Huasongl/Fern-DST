import sys,json,asyncio,tempfile,time,unittest,copy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
root=Path(__file__).resolve().parents[2]
from .test_buddy_forage import snapshot
from team_capabilities.camp.buddy_camp import base_plan,notes,menu,remedy,materials
from team_capabilities.runtime.buddy_roles import Router,put,read,lease
from team_capabilities.execution.buddy_forage import Forager
from executor.board_contract import validate_team_plan
from executor.companion_tasks import CompanionTasks
from common.camp_work import target_error
def fixture():
    s=snapshot()
    row=s['members']['buddy1']
    row.update(review_reason=None,current_task_board=None)
    row['observation']['world']['world_id']='sample'
    row['observation']['buddy'].update(health=20,health_max=125,sanity=40,sanity_max=150,hunger=90,inventory={})
    s['members']['buddy2']=copy.deepcopy(row)
    return s
class Check(unittest.TestCase):
    def setUp(self):
        self.s=fixture()
        self.r=self.s['members']['buddy2']
        self.o=self.r['observation']
        self.o['capabilities'].extend(['cook_meal','craft','place','heal','home'])
        self.o['foods']=[dict(prefab='perogies',health_delta=40,hunger_delta=37,sanity_delta=5),dict(prefab='taffy',health_delta=-3,hunger_delta=25,sanity_delta=15)]
    def test_health(self):
        self.o['healers']=[dict(prefab='healingsalve',health_delta=20)]
        self.assertEqual(remedy(self.o,[])['type'],'heal')
        self.assertEqual(Forager('buddy2').patch(self.r,10)['tasks'][0]['target']['type'],'heal')
    def test_sanity(self):
        self.o['buddy']['health']=120
        self.assertEqual(remedy(self.o,[])['prefab'],'perogies')
        self.assertIsNone(remedy(self.o,[{'target':{'type':'give_buddy','prefab':'perogies'}}]))
    def test_seed_stock(self):
        from team_capabilities.execution.buddy_forage import choose
        self.o['foods']=[dict(prefab='seeds',health_delta=0,hunger_delta=4,sanity_delta=0)]
        self.o['nearby']=[]
        self.o['buddy']['hunger']=50
        self.assertIsNone(remedy(self.o,[]))
        self.assertIsNone(choose(self.o,[],False))
        self.o['buddy']['hunger']=8
        self.assertEqual(remedy(self.o,[])['prefab'],'seeds')
        self.o['foods'].append(dict(prefab='meatballs',health_delta=3,hunger_delta=62,sanity_delta=5))
        self.assertEqual(remedy(self.o,[])['prefab'],'meatballs')
    def test_production(self):
        self.o['places']={'home':dict(x=1,z=3)}
        self.o['farm']={'has_field':False,'options':[]}
        self.o['recipes']={'farm_plow_item':dict(ready=True,supported=True,product='farm_plow_item',placement=False)}
        t=base_plan(self.o,{},[])['按序推进'][0]['候选动作']
        self.validate(t)
        self.assertEqual(t['prefab'],'farm_plow_item')
        self.o['farm']['plowing']=True
        self.assertEqual(base_plan(self.o,{},[])['按序推进'],[])
        self.o['farm']={'has_field':True,'options':[dict(id='sow_123_seeds')]}
        self.assertEqual(base_plan(self.o,{},[])['农田']['plot_id'],'sow_123_seeds')
    def test_ingredients(self):
        a=dict(ingredients=[dict(prefab='boards',count=3)])
        r={'boards':dict(ingredients=[dict(prefab='log',count=4)],supported=True)}
        self.assertEqual(materials(a,r,dict(boards=1,log=3)),{'log':5})
    def test_home(self):
        center={'x':2,'z':3}
        self.o['buddy']['position']=center
        self.o['places']={'home':center,'buildings':[dict(id='building:1',prefab='researchlab',status='observed',**center)]}
        self.o['recipes']={n:dict(product=n,placement=True,supported=True,ready=True) for n in ('researchlab','treasurechest')}
        self.o['recipes']['cookpot']=dict(product='cookpot',placement=True,supported=True,ready=False,ingredients=[{'prefab':'charcoal','count':6}])
        a=base_plan(self.o,{},[])
        self.assertIn('cookpot',a['暂缓'])
        t=a['按序推进'][0]['候选动作']
        self.assertEqual(t['prefab'],'treasurechest')
        self.assertEqual(CompanionTasks.recipe_action(t,self.o)[0],'place')
        self.validate(t)
    def validate(self,t):
        raw={'assignments':{'buddy2':dict(reply='准备好了',tasks=[dict(t,id='step1')])}}
        validate_team_plan(raw,dict(self.s,request_ids=['buddy2']))
    def test_pot(self):
        bid='building:14'
        ing=['berries']*3+['smallmeat']
        pot=dict(phase='closed',items=[],contents_known=True,building_id=bid,prefab='cookpot')
        self.o.update(camp_work=dict(available=True,fixtures=[pot],meals=[dict(product='meatballs',ingredients=ing)]),
                      places=dict(buildings=[dict(id=bid,prefab='cookpot',status='observed')]))
        self.o['buddy']['inventory']=dict(berries=2,smallmeat=1)
        self.assertEqual(menu(self.o,[])['还缺'],{'berries':1})
        self.o['buddy']['inventory']['berries']=3
        action=menu(self.o,[])['可做']
        self.assertFalse(target_error(action,self.o))
        self.validate(action)
        pot['phase']='unavailable'
        self.assertFalse(menu(self.o,[]))
    def test_mailbox_legacy_fields(self):
        from team_capabilities.runtime.buddy_roles import mailbox_plan
        plan = dict(tasks=[dict(type="move_to", x=128, z=370)], cancel=["old"])
        msg = dict(plan=plan, reply="我去池塘", chat="ignored")
        clean = mailbox_plan(msg)
        self.assertEqual(clean, dict(tasks=plan["tasks"], reply=msg["reply"], cancel_task_ids=["old"]))
        self.assertIn("cancel", plan)
        for bad in (dict(cancel=True), dict(cancel=[""]), dict(cancel=[{}]),
                    dict(cancel_task_ids=[]), dict(other=True)):
            with self.assertRaises(ValueError):
                mailbox_plan(dict(plan={**plan, **bad}))

    def test_handoff(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)
            router=Router(path)
            client=SimpleNamespace(handled={},finished={},pending=None,rpc=AsyncMock(return_value={'accepted':True,'versions':{'buddy1':'v2'}}))
            def step():
                router.retry=0
                return asyncio.run(router.take(client,self.s))
            def send(task):
                put(path/'answer.json',dict(request=read(path/'request.json')['request'],plan=dict(reply='出发',tasks=[task])))
                step()
            self.assertFalse(step())
            put(path/'lease.json',dict(provider='antigravity',until=time.time()+550,id='a'))
            self.assertTrue(step())
            req=read(path/'request.json')
            self.assertEqual(req['role'],'buddy1')
            self.assertNotIn('token',json.dumps(req))
            self.s['members']['buddy1']['version']='changed'
            send(dict(type='stay'))
            client.rpc.assert_not_called()
            send(dict(type='give_buddy',target_buddy_id='self',prefab='carrot',count=1))
            self.assertFalse(read(path/'receipt.json')['accepted'])
            step()
            send(dict(type='inventory',prefab='cutgrass',count=3,allow_search=True))
            self.assertTrue(read(path/'receipt.json')['accepted'])
            self.assertEqual(list(client.rpc.call_args_list[0].kwargs['board']['assignments']),['buddy1'])
            step()
            self.assertEqual(client.rpc.call_count,2)
            # The same mailbox shape that previously stalled the pond approach.
            def legacy(task):
                put(path/'answer.json',dict(request=read(path/'request.json')['request'],
                    reply='我去池塘',chat='',plan=dict(cancel=[],tasks=[task])))
                step()
            legacy(dict(type='give_buddy',target_buddy_id='self',prefab='carrot',count=1))
            self.assertFalse(read(path/'receipt.json')['accepted'])
            self.assertEqual(client.rpc.call_count,2)
            step()
            legacy(dict(id='pond1',type='move_to',x=128,z=370,arrival_radius=3))
            self.assertTrue(read(path/'receipt.json')['accepted'])
            self.assertEqual(client.rpc.call_count,4)
            put(path/'lease.json',dict(provider='antigravity',until=time.time()-1,id='a'))
            self.assertFalse(step())
            self.assertFalse(read(path/'request.json')['active'])
if __name__=='__main__':unittest.main()
