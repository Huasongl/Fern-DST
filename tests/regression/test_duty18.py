import copy,json,unittest,tempfile
from pathlib import Path
from unittest.mock import patch
from team_capabilities.runtime import buddy_config as cfg
from team_capabilities.execution import buddy_forage as forage
from team_capabilities.camp.buddy_supply import opening_exchange,opening_safe,trail_stop,camp_cooking_fire
from .test_squad4_handoff_and_evening import sync_household
from . import test_opening_routes as routes

class Duty(unittest.TestCase):
    def setUp(self):
        t=routes.Opening()
        t.setUp()
        self.rows=t.rows
        self.obs=t.obs
        for o in t.obs.values():
            o['capabilities']+=['work','equip','place']
            o['equipment'][0]['fuel_percent']=1
        sync_household(self.rows)

    def test_activity_listener(self):
        r=self.rows['buddy1']
        actor=forage.Forager('buddy1')
        t=dict(id='collect',status='ready',target=dict(type='inventory',prefab='twigs'))
        r.update(review_reason=None,current_task_board={'tasks':[t]})
        self.assertTrue(forage.local_work_in_progress(r,actor,4))
        r['interaction']['instruction']='回营'
        self.assertFalse(forage.local_work_in_progress(r,actor,4))
        r['interaction']['instruction']=None
        t['status']='blocked'
        self.assertFalse(forage.local_work_in_progress(r,actor,4))
        t['status']='done'
        actor.owned={'collect'};actor.cooldown=5
        self.assertTrue(forage.local_work_in_progress(r,actor,4))
        self.assertFalse(forage.local_work_in_progress(r,actor,6))

    def test_team_routing(self):
        from team_capabilities.planning import model_backend
        from mcp_agent import external_backends as api
        original=api.ExternalAgentBackend
        self.addCleanup(setattr,api,'ExternalAgentBackend',original)
        model_backend.install_backend(api)
        c=cfg.load_config(Path(__file__).resolve().parents[2]/'team_config.example.json')
        c['shared_codex_planner']=True
        with tempfile.TemporaryDirectory() as td,patch.object(model_backend,'load_config',return_value=c),patch('team_capabilities.runtime.buddy_roles.lease',return_value=None),patch.object(model_backend,'line_of'):
            backend=api.ExternalAgentBackend('codex',memory_root=Path(td))
            calls=[]
            def plan(ctx,spec,cancel,*,world_id,slot_role):
                calls.append((slot_role,tuple(ctx['request_ids'])))
                return {'assignments':[], '_assistant_message':'{}','_catalogs':{}}
            def run(ids):
                backend.plan_companion(dict(members=self.rows,request_ids=ids,interaction={}),[],None,world_id='W')
            with patch.object(backend,'_plan_group',side_effect=plan):
                run(list(self.rows))
                run(['buddy2'])
                self.assertEqual(len(calls),5)
                self.assertCountEqual(calls[:4],[(f"companion_{k}",(k,)) for k in self.rows])
                self.assertEqual(calls[-1],("companion_buddy2",("buddy2",)))
                calls.clear()
                c['shared_codex_planner']=False
                run(['buddy1','buddy3'])
                self.assertEqual({n for n,_ in calls},{'companion_buddy1','companion_buddy3'})
                c["shared_codex_planner"]=True
                self.rows={key:copy.deepcopy(self.rows[key]) for key in ("buddy1","buddy2")}
                for key,prefab,guid in (("buddy1","wendy",51),("buddy2","wilson",52)):
                    obs=self.rows[key]["observation"]
                    obs.update(host_manager=key=="buddy1", owner=dict(guid=51))
                    obs["buddy"].update(prefab=prefab,guid=guid)
                calls.clear()
                run(["buddy1","buddy2"])
                self.assertCountEqual(calls,[("companion_buddy1",("buddy1",)),("companion_buddy2",("buddy2",))])
                run(["buddy2"])
                self.assertEqual(calls[-1],("companion_buddy2",("buddy2",)))
                self.assertTrue(c["shared_codex_planner"])

    def test_passive_scan_and_threat(self):
        r=self.rows['buddy3'];e=dict(prefab='rabbit',hostile=False)
        self.obs['buddy3']['enemies']=[e]
        self.assertTrue(opening_safe(r,'buddy3'))
        e['targeting_buddy']=True
        self.assertFalse(opening_safe(r,'buddy3'))

    def test_pick_or_ingredient_handoff(self):
        a=self.obs['buddy4']
        a['equipment'].append(dict(prefab='pickaxe',tools=['MINE'],usable=True,equipped=False,guid=123))
        a['buddy']['inventory']['pickaxe']=1
        sync_household(self.rows)
        self.assertEqual(opening_exchange(self.rows)['buddy4']['prefab'],'pickaxe')
        a['equipment'][1]['equipped']=True
        self.assertNotIn('buddy4',opening_exchange(self.rows))
        o=self.obs['buddy3'];o['buddy']['inventory']['flint']=2
        o['recipes']['pickaxe']=dict(ready=True,supported=True)
        sync_household(self.rows)
        self.assertEqual(trail_stop(self.rows['buddy3'],'buddy3',())['recipe_id'],'pickaxe')
        a['buddy']['inventory'].pop('pickaxe')
        for k in ('buddy3','buddy1'):self.obs[k]['buddy']['inventory']['flint']=1
        sync_household(self.rows)
        self.assertEqual(opening_exchange(self.rows)['buddy1']['prefab'],'flint')

    def test_meat_at_home(self):
        o=self.obs['buddy2'];r=self.rows['buddy2']
        o['places']['home']['prefab']='multiplayer_portal'
        o['recipes']['campfire']=dict(ready=True,product='campfire',supported=True,placement=True,ingredients=[dict(prefab='log',count=2),dict(prefab='cutgrass',count=3)])
        self.assertIsNone(camp_cooking_fire(r,'buddy2',()))
        r['_raw_meat_at_home']=True
        self.assertEqual(camp_cooking_fire(r,'buddy2',())['prefab'],'campfire')
        o['places']['buildings']=[dict(x=0,z=0,prefab='firepit',status='observed')]
        self.assertIsNone(camp_cooking_fire(r,'buddy2',()))
