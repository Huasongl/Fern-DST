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
    def test_late_builds_recalculate_and_fish_requires_personal_rod(self):
        rows=crew()
        for r in rows.values():
            r["observation"]["world"].update(day=16)
            r["household"]["buildings"]=["cookpot","firepit","researchlab2","tent"]
        rows["buddy4"]["observation"]["buddy"]["inventory"].update(spear_wathgrithr=1,wathgrithrhat=1)
        s=Survey()
        state=s.summary(rows,40,{})
        for p in ("charcoal","rocks","goldnugget","log","twigs"):
            self.assertEqual(state["needs"][p],0)
        proposed=dict(jobs={k:dict(job="fish") for k in rows})
        self.assertEqual(normalize(proposed,state)["buddy4"]["job"],"local")
        rows["buddy4"]["observation"]["buddy"]["inventory"]["fishingrod"]=1
        later=s.summary(rows,42,{})
        self.assertNotEqual(event_key(state),event_key(later))
        self.assertEqual(normalize(proposed,later)["buddy4"]["job"],"fish")
        self.assertEqual(normalize(proposed,later)["buddy1"]["job"],"local")

    def test_shared_nursery_does_not_count_carried_roots_or_multiple_witnesses_as_planted(self):
        rows=crew()
        rows["buddy1"]["observation"]["buddy"]["inventory"].update(dug_grass=3,dug_berrybush2=1)
        for k in ("buddy2","buddy3"):
            rows[k]["observation"]["farm"]=dict(nursery=dict(full=True,plants=dict(grass=4),barren=dict(grass=2)))
        state=Survey().summary(rows,40,{})
        self.assertEqual(state["nursery"],dict(carried=dict(buddy1=dict(grass=3,berrybush=1)),
                                                planted=dict(grass=4),barren=dict(grass=2)))

    def test_durable_sites_outlive_scans_and_reload_but_not_loss_or_a_new_world(self):
        from team_capabilities.perception.survey_cache import SurveyCache
        rows=crew()
        o=rows["buddy2"]["observation"]
        sites=[dict(prefab=k,guid=n,status="observed",x=n,z=0)
               for n,k in enumerate(("researchlab","cookpot","firepit","tent","campfire"),1)]
        o["places"]["buildings"]=sites
        s=Survey()
        state=s.summary(rows,10,{})
        self.assertEqual(set(state["buildings"]),{"researchlab","cookpot","firepit","tent"})
        o["places"]["buildings"]=[]
        with TemporaryDirectory() as root:
            cache=SurveyCache(root,"test")
            cache.save(s,10)
            s=Survey()
            cache.restore(s,25)
            self.assertEqual(s.summary(rows,25,{})["buildings"],state["buildings"])
        o["places"]["buildings"]=[dict(sites[1],status="missing")]
        self.assertEqual(s.summary(rows,26,{})["needs"]["charcoal"],6)
        o["places"]["buildings"]=[dict(sites[1],status="unconfirmed")]
        self.assertNotIn("cookpot",s.summary(rows,27,{})["buildings"])
        fresh=crew()
        for r in fresh.values():r["observation"]["world"]["world_id"]="next"
        self.assertEqual(s.summary(fresh,1,{})["buildings"],[])

    def test_miner_recovers_lost_pick_after_science_with_revival_penalty(self):
        from types import SimpleNamespace
        from team_capabilities.execution.team_orders import field_orders
        from team_capabilities.perception.safety import immediate_risk
        rows=crew()
        k="buddy3"
        r=rows[k]
        o=r["observation"]
        o["equipment"]=[]
        o["buddy"].update(health=37.5,health_cap=37.5,inventory=dict(torch=1,flint=4,twigs=5))
        o["recipes"]=dict(pickaxe=dict(product="pickaxe",supported=True,ready=True,
                         ingredients=[dict(prefab=p,count=2) for p in ("flint","twigs")]))
        r["household"]["buildings"]=["researchlab"]
        r["household"]["members"][k].update(stock=o["buddy"]["inventory"],available=dict(flint=2,twigs=2))
        r["_strategy"]=dict(job="mine",needs=dict(rocks=9))
        client=SimpleNamespace(offers={})
        self.assertTrue(immediate_risk(o))
        field_orders(client,rows,set(),{},50)
        self.assertEqual(client.offers[k][1]["recipe_id"],"pickaxe")
        client.offers.clear()
        o["buddy"]["health"]-=1
        field_orders(client,rows,set(),{},51)
        self.assertFalse(client.offers)
        o["buddy"]["health"]=37.5
        field_orders(client,rows,set(),{k:{"craft"}},52)
        self.assertFalse(client.offers)

    def test_cold_interrupts_work_and_uses_live_fire_only(self):
        from executor.team_runner import field_heat,field_meal
        o=crew()["buddy1"]["observation"]
        o["capabilities"]+=["thermal","place","refuel","visit_building","eat"]
        o["buddy"].update(temperature=4,freezing=True,hunger=12,inventory=dict(log=3,cutgrass=4,froglegs=1))
        o["foods"]=[dict(prefab="froglegs",count=1,hunger_delta=12.5,health_delta=0,sanity_delta=-10)]
        o["recipes"]=dict(campfire=dict(supported=True,ready=True,placement=True))
        tasks=[dict(status="ready",target=dict(type="explore"))]
        o["places"]["buildings"]=[dict(id="old",prefab="campfire",status="unconfirmed",distance=90)]
        self.assertEqual(field_heat(o,tasks,4,None)[0],"place")
        self.assertIsNone(field_heat(o,tasks,6,4))
        o["places"]["buildings"].append(dict(id="building:9",prefab="firepit",status="observed"))
        f=dict(prefab="firepit",building_id="building:9",lit=True,distance=7)
        o["refueling"]=dict(targets=[f])
        self.assertEqual(field_heat(o,tasks,7,4)[0],"visit_building")
        f.update(distance=2,lit=False)
        self.assertEqual(field_heat(o,tasks,8,4)[0],"refuel")
        f.update(lit=True)
        self.assertEqual(field_heat(o,tasks,9,4)[0],"warm")
        self.assertTrue(field_meal(o,tasks,10,4,0)[1]["roast_nearby"])
        o["buddy"].update(temperature=15,freezing=False)
        self.assertIsNone(field_heat(o,tasks,12,4))
        self.assertEqual(field_heat(o,tasks,12,4,True)[0],"warm")
        o["guarding"]=True
        self.assertIsNone(field_heat(o,tasks,13,4,True))

    def test_starving_with_raw_meat_can_start_fire_then_roast_without_duplication(self):
        from executor.team_runner import field_meal
        o=crew()["buddy1"]["observation"]
        o["capabilities"]+=["place","eat"]
        o["buddy"].update(hunger=10,inventory=dict(log=3,cutgrass=4,smallmeat=1))
        o["foods"]=[dict(prefab="smallmeat",count=1,hunger_delta=12.5,health_delta=0,sanity_delta=-10)]
        o["recipes"]=dict(campfire=dict(supported=True,ready=True,placement=True))
        self.assertEqual(field_meal(o,[],1,None,0)[0],"place")
        self.assertTrue(field_meal(o,[],4,2,0)[1]["roast_nearby"])
        self.assertIsNone(field_meal(o,[],15,2,0))

    def test_charcoal_scout_stops_short_and_never_ignites_by_memory(self):
        from team_capabilities.execution.team_orders import charcoal_scout
        from common.coordinates import validate_point
        rows=crew()
        r=rows["buddy3"]
        o=r["observation"]
        o["perception"]["cell_size"]=4
        o["equipment"]+=[dict(usable=True,prefab="torch",fuel_percent=.9),
                         dict(usable=True,prefab="axe",tools=["CHOP"])]
        d=Director()
        d.survey.sites["log",123]=((4,0),(135,0),40,"work_targets")
        leg=charcoal_scout(d,"buddy3",r,40,set(),set())
        self.assertEqual(leg["type"],"move_to")
        self.assertAlmostEqual(leg["x"],128.5)
        validate_point(leg)
        o["world"]["israining"]=True
        self.assertIsNone(charcoal_scout(d,"buddy3",r,110,set(),set()))

    def test_guard_preempts_handoff_until_contact_breaks(self):
        from executor.team_runner import transfer_paused
        o=crew()["buddy4"]["observation"]
        o["enemies"]=[dict(prefab="hound",targeting_buddy=True)]
        self.assertTrue(transfer_paused(o,"give_buddy",5,0))
        self.assertFalse(transfer_paused(o,"attack",5,0))
        o.update(enemies=[],guarding=True)
        self.assertTrue(transfer_paused(o,"give_buddy",6,0))
        o["guarding"]=False
        self.assertTrue(transfer_paused(o,"give_buddy",7,8))
        self.assertFalse(transfer_paused(o,"give_buddy",9,8))

    def test_night_switch_requires_independent_fire(self):
        from executor.companion_tasks import CompanionTasks
        o=crew()["buddy4"]["observation"]
        o["world"]["phase"]="night"
        o["equipment"]=[dict(slot="hands",guid=1,prefab="torch",usable=True,equipped=True,damage=17),
                        dict(slot="hands",guid=2,prefab="pickaxe",usable=True,damage=27.2)]
        equip=CompanionTasks._combat_gear_equip
        self.assertIsNone(equip(o,"hound"))
        o["refueling"]=dict(targets=[dict(prefab="campfire",lit=True,distance=2)])
        self.assertEqual(equip(o,"hound"),2)
        o["equipment"].append(dict(slot="hands",guid=3,prefab="spear_wathgrithr",usable=True,damage=42))
        self.assertEqual(equip(o,"hound"),3)

    def test_orphan_mine_hint_is_a_one_visit_survey_not_a_work_order(self):
        rows=crew()
        r=rows["buddy3"]
        o=r["observation"]
        o["buddy"]["inventory"].update(rocks=0,goldnugget=0)
        o.update(work_targets=[],work_targets_complete=True)
        o["perception"]["cell_size"]=4
        survey=Survey()
        survey.mine_landings[(5,0)]=(172,8)
        survey.unsafe[(5,0)]=100
        self.assertEqual(survey.mineral_scouts(),[])
        survey.unsafe.clear()
        r["_strategy"]=dict(job="mine",mineral_scouts=survey.mineral_scouts())
        q=QuarryTrip()
        step=q.offer(rows,set(),{})
        self.assertEqual(step,dict(type="move_to",x=172,z=8,arrival_radius=4))
        q.accepted(r,step)
        self.assertIsNone(q.offer(rows,set(),{}))
        o["buddy"]["position"]=dict(x=170,z=8)
        survey.read(o,100)
        self.assertFalse(survey.mineral_scouts())

    def test_cook_before_chores_with_recent_fire_receipt(self):
        from executor.team_runner import field_meal
        o=crew()["buddy1"]["observation"]
        o["capabilities"].append("eat")
        o["buddy"].update(hunger=0,inventory=dict(froglegs=2,smallmeat=2))
        o["foods"]=[dict(prefab="froglegs",count=2,health_delta=0,sanity_delta=-10,hunger_delta=12.5)]
        tasks=[dict(status="ready",target=dict(type="structure",prefab="campfire"))]
        fire=lambda:field_meal(o,tasks,20,18,0)
        self.assertTrue(fire()[1]["roast_nearby"])
        self.assertIsNone(field_meal(o,tasks,30,18,0))
        o["refueling"]=dict(targets=[dict(prefab="firepit",lit=True,building_id="pit",distance=5)])
        o["places"]["buildings"]=[dict(id="pit",status="observed",prefab="firepit",x=80,z=0)]
        self.assertEqual(fire(),("move",dict(x=80,z=0)))
        o["refueling"]["targets"][0]["distance"]=2
        self.assertTrue(fire()[1]["roast_nearby"])
        o["guarding"]=True
        self.assertIsNone(fire())
        o["guarding"]=False
        o["buddy"]["hunger"]=70
        self.assertIsNone(fire())

    def test_cooking_before_emergency_eating(self):
        from executor.team_runner import trail_stop
        from team_capabilities.survival.buddy_ration20 import cooking_step
        from team_capabilities.execution.buddy_forage import choose
        r=crew()["buddy1"]
        o=r["observation"]
        o["capabilities"]+=["eat","place"]
        b=o["buddy"]
        b.update(hunger=0)
        b["inventory"].update(froglegs=2,cutgrass=8,log=8)
        o["foods"]=[dict(prefab="froglegs",count=2,health_delta=0,sanity_delta=-10,hunger_delta=12.5)]
        o["recipes"]=dict(campfire=dict(ready=True,supported=True,placement=True,product="campfire",
            ingredients=[dict(prefab="log",count=2),dict(prefab="cutgrass",count=3)]))
        self.assertEqual(food_days(b,Counter(froglegs=2)),0)
        self.assertIsNone(trail_stop(o,"buddy1",[]))
        self.assertIsNone(choose(o,[],False,allow_forage=False))
        task=cooking_step(r,"buddy1",())
        self.assertEqual((task["prefab"],task["radius"]),("campfire",3))
        self.assertIsNone(cooking_step(dict(r,_no_field_fire=True),"buddy1",()))
        r["current_task_board"]["tasks"]=[dict(status="done",target=task)]
        self.assertIsNone(cooking_step(r,"buddy1",()))
        self.assertEqual(cooking_step(dict(r,_check_placed_fire=True),"buddy1",())["type"],"eat")
        o["refueling"]=dict(targets=[dict(prefab="campfire",lit=True,distance=2)])
        self.assertEqual(trail_stop(o,"buddy1",[]),("eat","froglegs"))
        self.assertEqual(choose(o,[],False,allow_forage=False)["prefab"],"froglegs")

    @patch.dict("os.environ", DST_BUDDY_CONFIG=str(ROOT / "team_config.example.json"))
    def test_chat_is_personal_and_urgent_calls_bypass_casual_pacing(self):
        from team_capabilities.voice import buddy_exchange as exchange
        from unittest.mock import patch
        rows=crew()
        snap={"members":rows}
        channel=exchange.Table()
        with patch.object(exchange,"post"), patch.object(exchange.time,"monotonic",return_value=100) as clock:
            channel.update(snap)
            channel.said("buddy1","刚看到一群兔子。")
            self.assertFalse(channel.allow("buddy1","好多草。",None))
            self.assertTrue(channel.allow("buddy2","我也看见了。",None))
            channel.said("buddy2","火边挺暖和。",planned=True)
            self.assertTrue(channel.allow("buddy3","我在采石。",None))
            rows["buddy1"]["observation"]["buddy"]["hunger"]=10
            rows["buddy2"]["observation"]["escape"]=True
            channel.update(snap)
            self.assertTrue(channel.allow("buddy1","饿得不行，谁有吃的？",None))
            self.assertTrue(channel.allow("buddy2","救我，猎犬来了！",None))
            channel.said("buddy2","救我，猎犬来了！")
            self.assertFalse(channel.allow("buddy2","救命！",None))
            self.assertTrue(channel.allow("buddy4","救命！",None))
            self.assertTrue(channel.allow("buddy3","我带金子回来啦。",None))
            self.assertFalse(channel.read(["buddy3"])["近期已聊，可少说"])
            self.assertTrue(channel.read(["buddy1"])["本人有风险，优先求助或提醒"])
            clock.return_value=125
            self.assertTrue(channel.allow("buddy1","池塘这边也有矿！",None))
            self.assertFalse(channel.allow("buddy1","刚看到一群兔子。",None))
            channel.update(dict(snap,paused=True))
            self.assertFalse(channel.allow("buddy3","救命！",None))
            self.assertEqual(channel.read(["buddy3"]),{})

    @patch.dict("os.environ", DST_BUDDY_CONFIG=str(ROOT / "team_config.example.json"))
    def test_chat_declining_a_job_does_not_mute_a_warning(self):
        from team_capabilities.voice.buddy_exchange import PlanConversation, Table
        from team_capabilities.planning.buddy_campaign import identity
        from unittest.mock import patch
        rows=crew()
        for row in rows.values():row["version"]="v1"
        rows["buddy4"]["observation"]["escape"]=True
        speaker="buddy4"
        channel=Table()
        with patch("team_capabilities.voice.buddy_exchange.post"):
            channel.update(dict(members=rows))
            channel.said("buddy1","这边有草。")
            report=(100,((speaker,"救命！",identity(rows[speaker])),))
            self.assertEqual(PlanConversation().next_line(report,rows,channel,101)[:2],(speaker,"救命！"))
            rows[speaker]["intent_version"]=2
            self.assertIsNone(PlanConversation().next_line(report,rows,channel,101))

    def test_night_reply_cancelled_when_someone_returns_to_work(self):
        from team_capabilities.voice.buddy_exchange import PlanConversation
        from team_capabilities.planning.buddy_campaign import identity
        from types import SimpleNamespace
        rows=crew()
        for r in rows.values():
            r["version"]="version"
            o=r["observation"]
            o["world"]["phase"]="night"
            o["refueling"]=dict(targets=[dict(prefab="campfire",lit=True,distance=2)])
        channel=SimpleNamespace(available=set(rows),recent=[],players=[],local_active=True,safe=True)
        d=Director()
        d.fireside=(1,tuple((k,k,identity(rows[k])) for k in ("buddy1","buddy2")))
        c=PlanConversation()
        report=c.fireside_turn(d,rows,channel,100)
        turn=c.next_line(report,rows,channel,100)
        self.assertEqual(turn[0],"buddy1")
        c.sent(turn,100)
        channel.recent.append((100,*turn[:2]))
        rows["buddy2"]["active_task_id"]="new_work"
        self.assertIsNone(c.next_line(None,rows,channel,106))
        self.assertIsNone(c.pending)

    def test_persistent_survey_only_restores_matching_world(self):
        from team_capabilities.perception.survey_cache import SurveyCache
        with TemporaryDirectory() as root:
            s=Survey()
            s.read(crew()["buddy3"]["observation"],50)
            cache=SurveyCache(root,"test")
            cache.save(s,50)
            other=Survey()
            SurveyCache(root,"other").restore(other,60)
            self.assertFalse(other.sites)
            cache.restore(other,60)
            self.assertEqual(len(list(other.resource_sites("goldnugget"))),3)
            fresh=Survey()
            cache.restore(fresh,5)
            self.assertFalse(fresh.sites)

    def test_known_ore_uses_actual_coordinates_instead_of_a_water_midpoint(self):
        from team_capabilities.expedition.buddy_quarry import approach_deposit
        o=crew()["buddy3"]["observation"]
        o["perception"]["cell_size"]=4
        ore=dict(x=226,z=32)
        self.assertEqual(approach_deposit(o,ore,72),
                         dict(type="move_to",x=226,z=32,arrival_radius=4))
        self.assertEqual(approach_deposit(o,ore,48),approach_deposit(o,ore,78))

    def test_strategy_rebuilds_on_join_and_leave_without_losing_geography(self):
        rows = crew()
        for r in rows.values():
            r["interaction"]["enabled"] = False
        director = Director()
        for size in (2, 3, 4, 3):
            group = dict(list(rows.items())[:size])
            self.assertTrue(director.update(group, 10, None, None))
            self.assertEqual(set(director.current["actors"]), set(group))
            self.assertIsNone(director.sid)
            director.sid = "previous-roster"
        self.assertTrue(list(director.survey.resource_sites("goldnugget")))
        self.assertFalse(director.update({"buddy1":rows["buddy1"]}, 11, None, None))
        self.assertIsNone(director.sid)

    def test_rejoin_keeps_survey_but_not_commands_and_new_world_clears(self):
        d=Director()
        rows=crew()
        d.world="test"
        d.survey.summary(rows,10,{})
        d.jobs["buddy2"]=dict(job="mine")
        d.suspend()
        self.assertFalse(d.jobs)
        self.assertEqual(len(list(d.survey.resource_sites("goldnugget"))),3)
        rows["buddy3"]["observation"]["work_targets"]=[]
        for r in rows.values():
            r["observation"]["world"]["world_id"]="new"
            r["interaction"]["enabled"]=False
        d.update(rows,12,None,None)
        self.assertFalse(list(d.survey.resource_sites("goldnugget")))

    def test_known_mine_survives_dense_grass_and_cannot_be_reserved_twice(self):
        from team_capabilities.execution.team_orders import route as team_route
        rows=crew()
        miner=rows["buddy3"]
        o=miner["observation"]
        d=Director()
        d.world="test"
        o["work_targets"]=[dict(o["work_targets"][0],x=176,z=12)]
        d.survey.summary(rows,10,{})
        o["work_targets"]=[]
        o["nearby"]=[dict(guid=200+i,prefab="grass",product="cutgrass",x=32*(10+i//30),z=i%30)
                     for i in range(620)]
        state=d.survey.summary(rows,1010,{})
        self.assertIn("goldnugget",payload(state,None)["areas"][0]["items"])
        miner["_strategy"]=dict(job="mine",area=None,resource="goldnugget",areas=[])
        used=set()
        self.assertEqual(team_route(d,"buddy3",miner,1010,set(),used),
                         dict(type="move_to",x=176,z=12,arrival_radius=4))
        self.assertIsNone(team_route(d,"buddy3",miner,1075,set(),used))
        d.survey.unsafe[5,0]=1200
        self.assertIsNone(team_route(d,"buddy3",miner,1075,set()))
        d.survey.unsafe.clear()
        o["work_targets"]=[dict(guid=10,prefab="rock2",remaining=0,x=176,z=12)]
        d.survey.summary(rows,1080,{})
        self.assertFalse(list(d.survey.resource_sites("goldnugget")))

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
        self.assertEqual(event_key(base),event_key(survey.summary(rows,41,{})))
        rows['buddy2']['observation']['places']['buildings']=[dict(prefab='researchlab',status='observed')]
        now=survey.summary(rows,42,{})
        self.assertNotEqual(event_key(base),event_key(now))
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
            self.assertEqual(rows['buddy3']['_strategy']['job'],'local')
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
            self.assertEqual(rows['buddy3']['_strategy']['job'],'local')
            rows['buddy3']['intent_version']=2
            await asyncio.wait_for(asyncio.shield(d.pending),2)
            d.update(rows,3,run,{})
            self.assertNotIn('buddy3',d.jobs)
            self.assertEqual(d.jobs['buddy4']['job'],'scout')
            self.assertIsNone(d.pending)
            d.reset()
            self.assertFalse(d.survey.sites)
