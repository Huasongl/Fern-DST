"""Fresh-install regressions. No game, model, copied snapshots or personal config."""
import asyncio
from collections import Counter
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Fern-DST/python'))

from team_capabilities.runtime.buddy_config import load_config
from team_capabilities.planning.buddy_campaign import Director
from team_capabilities.execution.team_orders import select_miner, _mine_handoff
from team_capabilities.perception.buddy_strategy import SLOTS, Survey, event_key, normalize, payload, food_days
from team_capabilities.expedition.buddy_quarry import QuarryTrip
from team_capabilities.combat.buddy_hunts import route
from team_capabilities.execution.buddy_forage import first_guard
from transport.metrics import TransportRecorder


def crew():
    members = {key: dict(verified=True, stock={}, reserved={}) for key in SLOTS}
    household = dict(world_id='test', complete=True, members=members, hunt_marks=[])
    rows = {}
    for i,(slot,role) in enumerate(zip(SLOTS, ('wendy','wilson','winona','wathgrithr'))):
        b = dict(guid=i+1,prefab=role,dead=False,inventory=dict(torch=1),position=dict(x=75,z=0),
                 hunger=140,health=140,sanity=140,hunger_max=150,health_max=150,sanity_max=150)
        members[slot]['stock'] = b['inventory']
        o = dict(buddy=b,buddy_id=slot,bound=True,sampled_at=40,places=dict(home=dict(id="home:1",x=0,z=0)),
                 equipment=[],world=dict(world_id='test',day=1,phase='day',season='autumn',seconds_until_next_phase=190),
                 perception=dict(points=[dict(x=4,z=8)]),sister_ready=True,
                 capabilities='collect work home equip inventory craft search move combat give_buddy'.split())
        rows[slot] = dict(observation=o,household=household,ready=True,intent_version=1,
                          interaction=dict(enabled=True,mode='autonomous',goal='survive'),
                          current_task_board=dict(tasks=[]))
    m = rows['buddy3']['observation']
    m['equipment'] = [dict(prefab='pickaxe',usable=True,tools=['MINE'],guid=42)]
    m['buddy']['inventory'].update(pickaxe=1,rocks=6,goldnugget=2)
    m['work_targets'] = [dict(guid=10+i,x=78+i,z=0,work='MINE',prefab='rock2',
        products=['rocks','goldnugget'],remaining=6,distance=3+i) for i in range(3)]
    rows['buddy2']['observation']['buddy']['inventory']['rocks']=4
    return rows


class Campaign(unittest.TestCase):
    def test_passing_courier_requires_contact_and_free_stock(self):
        rows = crew()
        miner, courier = rows['buddy3'], rows['buddy1']
        miner['_strategy'] = dict(job='mine')
        courier['_strategy'] = dict(job='deliver')
        def propose():
            offers={}
            _mine_handoff(offers, rows, set(), {})
            return offers
        self.assertEqual(propose()['buddy3'][1],dict(type='give_buddy',target_buddy_id='buddy1',
                                                    prefab='goldnugget',count=1))
        self.assertEqual(miner['observation']['buddy']['inventory']['goldnugget'],2)
        courier['observation']['buddy']['position']['x'] += 10
        self.assertFalse(propose())
        courier['observation']['buddy']['position']['x'] -= 10
        miner['household']['members']['buddy3']['reserved']['goldnugget']=2
        self.assertFalse(propose())

    def test_guard_can_spend_last_two_gold_on_helmet(self):
        r=crew()['buddy4']
        r['_strategy']=dict(job='hunt',guard_gold=2)
        o=r['observation']
        o['places']['home']['prefab']='multiplayer_portal'
        o['buddy']['inventory'].update(goldnugget=2,rocks=2,spear_wathgrithr=1)
        o['recipes']=dict(wathgrithrhat=dict(product='wathgrithrhat',supported=True,ready=True,
            ingredients=[dict(prefab=k,count=2) for k in ('rocks','goldnugget')]))
        self.assertEqual(first_guard(r,'buddy4',set())['recipe_id'],'wathgrithrhat')

    def test_keep_working_until_full(self):
        for day in (1,3,4):
            rows = crew()
            for r in rows.values():
                r['observation']['world']['day']=day
            row = rows['buddy3']
            row['_strategy'] = dict(job='mine')
            self.assertEqual(select_miner(rows,set()),'buddy3')
            trip=QuarryTrip()
            for count in (1,2,20):
                row['observation']['buddy']['inventory']['goldnugget']=count
                self.assertEqual(trip.offer(rows,set(),{})['prefab'],'goldnugget')
            row['observation']['buddy']['inventory']['goldnugget']=24
            self.assertEqual(trip.offer(rows,set(),{})['type'],'return_home')
            row['active_task_id']='in-flight'
            self.assertIsNone(trip.offer(rows,set(),{}))

    def test_hunting_shifts(self):
        for key in ('buddy1','buddy4'):
            row=crew()[key]
            row['_strategy']=dict(job='hunt',guard_days=1)
            bag=row['observation']['buddy']['inventory']
            bag['froglegs']=1
            self.assertEqual(route(row,key,set())['type'],'explore')
            bag['froglegs']=5
            self.assertEqual(route(row,key,set())['type'],'return_home')

    def test_kit_before_upgrade(self):
        row=crew()['buddy4']
        row['_strategy']=dict(job='hunt')
        o=row['observation']
        o['equipment']=[dict(prefab=n,usable=True) for n in ('wathgrithrhat','spear_wathgrithr')]
        o['recipes']=dict(hambat=dict(product='hambat',supported=True,ready=True,
            ingredients=[dict(prefab=k,count=n) for k,n in [('meat',2),('pigskin',1),('twigs',2)]]))
        bag=o['buddy']['inventory']
        bag.update(meat=2,pigskin=1,twigs=4)
        self.assertIsNone(first_guard(row,'buddy4',set()))
        bag['meat']=3
        self.assertEqual(first_guard(row,'buddy4',set())['recipe_id'],'hambat')

    def test_forecast_and_delta(self):
        rows=crew()
        guard=rows['buddy4']['observation']['buddy']
        guard['hunger']=0
        self.assertEqual(food_days(guard,Counter(berries=40,monstermeat=10)),0)
        survey=Survey()
        base=survey.summary(rows,40,{})
        self.assertEqual(base['areas'][0]['items']['goldnugget'],3)
        rows['buddy3']['observation']['buddy']['inventory']['goldnugget']+=1
        rows['buddy2']['observation']['places']['buildings']=[dict(prefab='researchlab',status='observed')]
        now=survey.summary(rows,42,{})
        self.assertEqual(event_key(base),event_key(now))
        self.assertIn('researchlab',now['buildings'])
        self.assertFalse(payload(now,base)['areas'])
        self.assertRaises(ValueError,normalize,dict(jobs={}),now)

    def test_bad_config(self):
        with TemporaryDirectory() as d:
            path=Path(d)/'cfg.json'
            path.write_text('{')
            self.assertRaises(ValueError,load_config,path)
            path.write_text('{"shared_codex_planner": true}')
            expected=load_config(path)
            path.write_text('[')
            with self.assertWarns(RuntimeWarning):
                self.assertEqual(load_config(path),expected)

    def test_rollover(self):
        with TemporaryDirectory() as d:
            path=Path(d)/'events.jsonl'
            log=TransportRecorder(path)
            log.max_bytes=1
            for n in range(3):log.write({'i':n})
            self.assertEqual(json.loads(path.read_text())['i'],2)
            self.assertEqual(json.loads(path.with_suffix('.jsonl.1').read_text())['i'],1)


class Background(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_reply_keeps_work_and_backs_off(self):
        rows=crew()
        d=Director()
        def invalid(*args):
            return '{"jobs":{}}', 'bad', {}
        with patch('team_capabilities.observability.model_metrics.record') as metric:
            d.update(rows,0,invalid,{})
            await asyncio.gather(d.pending, return_exceptions=True)
            d.update(rows,3,invalid,{})
            self.assertIsNone(d.pending)
            self.assertIsNone(d.sid)
            self.assertEqual(d.failures,1)
            self.assertEqual(rows['buddy3']['_strategy']['job'],'mine')
            self.assertFalse(metric.call_args.kwargs['ok'])
            self.assertGreater(d.next_call,3)
            d.reset()

    async def test_reject_changed_intent(self):
        rows=crew()
        d=Director()
        def run(spec,prompt,sid,cancel):
            return json.dumps(dict(jobs={k:dict(job='scout') for k in SLOTS})), 'test', {}
        with patch('team_capabilities.observability.model_metrics.record'):
            d.update(rows,0,run,{})
            self.assertEqual(rows['buddy3']['_strategy']['job'],'mine')
            rows['buddy3']['intent_version']=2
            await asyncio.wait_for(asyncio.shield(d.pending),2)
            d.update(rows,3,run,{})
            self.assertNotIn('buddy3',d.jobs)
            self.assertEqual(d.jobs['buddy4']['job'],'scout')
            self.assertIsNone(d.pending)
            d.reset()
            self.assertFalse(d.survey.sites)
