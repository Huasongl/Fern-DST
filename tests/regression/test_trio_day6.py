from unittest import TestCase

from executor.team_runner import field_meal, _cooking_radius
from executor.companion_tasks import CompanionTasks
from team_capabilities.planning.food_handoff import trio_provisions
from .test_duo_meal_rescue import row


class SixthNight(TestCase):
    def setUp(self):
        self.guard = row("wathgrithr",0,16.3)
        self.o = self.guard["observation"]
        self.b = self.o["buddy"]
        self.b.update(hunger_max=120, sanity=57, sanity_max=120, inventory={"froglegs":1})
        self.food = dict(prefab="froglegs",count=1,freshness="fresh",hunger_delta=12.5,
                         health_delta=0,sanity_delta=-10)
        self.o["foods"]=[self.food]

    def run_meal(self, tasks=()):
        return field_meal(self.o, tasks, 100, None, 0, has_teammates=True)

    def test_leaf_meat_before_long_return(self):
        self.o["world"]["phase"]="night"
        self.b.update(inventory={"plantmeat":2},hunger=3.28,sanity=21,in_light=True)
        self.food.update(prefab="plantmeat",count=2,sanity_delta=-10)
        route=[dict(status="ready",target=dict(type="return_home")),
               dict(status="blocked",target=dict(type="eat",prefab="plantmeat",count=1))]
        op,args=self.run_meal(route)
        self.assertEqual((op,args["prefab"],args["total_count"],args["roast_nearby"]),("eat","plantmeat",1,True))
        for change in (dict(in_light=False),dict(hunger=12),dict(inventory={})):
            before=self.b.copy()
            self.b.update(change)
            self.assertIsNone(self.run_meal(route))
            self.b.update(before)
        self.assertIsNone(self.run_meal([dict(status="ready",target=dict(type="give_buddy",prefab="plantmeat"))]))
        self.food["freshness"]="stale"
        self.assertIsNone(self.run_meal(route))

    def test_lost_fire_preempts_detour_and_rechecks_native_roast(self):
        action,args=self.run_meal([dict(status="blocked",target=dict(type="eat",prefab="froglegs",count=1))])
        self.assertEqual((action,args["prefab"],args["total_count"],args["roast_nearby"]),("eat","froglegs",1,True))
        self.o["refueling"]=dict(targets=[dict(lit=True,prefab="campfire",distance=4,x=4,z=0)])
        self.assertEqual(self.run_meal()[0],"move")
        self.o["refueling"]["targets"][0]["distance"]=2
        self.assertTrue(self.run_meal()[1]["roast_nearby"])

    def test_preserve_reservations_safety_and_diet(self):
        for change in [dict(sanity=45),dict(prefab="wendy"),dict(hunger=18.01),dict(inventory={})]:
            before=self.b.copy()
            self.b.update(change)
            self.assertIsNone(self.run_meal(),change)
            self.b.update(before)
        for change in [dict(freshness="stale"),dict(freshness=None),dict(health_delta=-1),
                       dict(container_guid=5),dict(count=0)]:
            self.o["foods"]=[dict(self.food,**change)]
            self.assertIsNone(self.run_meal(),change)
        self.o["foods"]=[self.food]
        self.assertIsNone(self.run_meal([dict(status="ready",target=dict(type="deposit",prefab="froglegs",count=1))]))
        self.o["escape"]=True
        self.assertIsNone(self.run_meal())

    def test_failed_fire_at_same_spot_does_not_consume_the_last_meal_window(self):
        self.o["recipes"]=dict(campfire=dict(supported=True,ready=True,placement=True))
        self.o["refueling"]=dict(targets=[dict(lit=True,prefab="firepit",distance=100)])
        self.b.update(hunger=17,sanity=51)
        pot=dict(type="cook_meal",building_id="building:1",ingredients=["froglegs","red_cap","twigs","twigs"])
        jobs=[dict(status="blocked",target=pot)]
        def decide(*jobs):
            return field_meal(self.o,jobs,100,None,0,has_teammates=True,failed_fire=(92,0,0))
        self.assertEqual(self.run_meal(jobs)[0],"place")
        self.b["free_slots"]=0
        self.assertEqual(self.run_meal(jobs)[0],"eat")
        self.b.update(hunger=30,free_slots=1)
        self.assertIsNone(decide(*jobs))
        self.b["position"]["x"]=8
        self.assertEqual(decide(*jobs)[0],"place")
        self.b.update(hunger=17,position=dict(x=0,z=0))
        self.assertEqual(decide(*jobs)[0],"eat")
        self.assertIsNone(decide(dict(status="ready",target=pot)))
        self.assertIsNone(decide(*jobs,dict(status="ready",target=dict(type="give_buddy",prefab="froglegs"))))
        self.o["places"]=dict(buildings=[dict(id="building:1",status="observed",distance=5)])
        self.assertIsNone(decide(*jobs))
        self.o.pop("places")
        self.b.update(sanity=30)
        self.assertIsNone(decide(*jobs))
        self.b["position"]["x"]=10
        self.assertEqual(decide(*jobs)[0],"place")
        self.o["refueling"]["targets"][0]["distance"]=2
        self.assertEqual(decide(*jobs)[0],"eat")
        self.o["escape"]=dict(threat_prefab="spiderden")
        self.assertIsNone(decide(*jobs))

    def test_day_seven_blocked_cook_does_not_require_starvation(self):
        self.o["world"]["phase"]="night"
        self.b.update(hunger=1.09, sanity=29, in_light=True, free_slots=0)
        route=[dict(status="blocked",target=dict(type="move_to",x=-309.92,z=-185.27)),
               dict(status="blocked",target=dict(type="cook_meal",ingredients=["froglegs"]+["berries_juicy"]*3)),
               dict(status="blocked",target=dict(type="eat",prefab="meatballs"))]
        op,args=self.run_meal(route)
        self.assertEqual((op,args["prefab"],args["total_count"],args["roast_nearby"]),("eat","froglegs",1,True))
        for key,value in [("in_light",False),("sanity",27),("hunger",6.1)]:
            before=self.b[key]
            self.b[key]=value
            self.assertIsNone(self.run_meal(route))
            self.b[key]=before
        self.o["escape"]={"threat_prefab":"frog"}
        self.assertIsNone(self.run_meal(route))

    def test_outer_ring_only_in_daylight(self):
        self.b["hunger"]=23
        self.o["recipes"]=dict(campfire=dict(supported=True,ready=True,placement=True))
        self.assertEqual(self.run_meal()[1]["radius"],5)
        self.o["world"]["phase"]="night"
        self.assertEqual(self.run_meal()[1]["radius"],2.5)
        self.o["perception"]=dict(hazards=["danger"])
        self.assertIsNone(self.run_meal())

    def test_queued_fish_does_not_delay_fire_until_first_rejection(self):
        self.b.update(hunger=27.65, hunger_max=150, inventory={"pondfish":1})
        self.food.update(prefab="pondfish",sanity_delta=0)
        self.o["recipes"]=dict(campfire=dict(supported=True,ready=True,placement=True))
        order=[dict(status="ready",target=dict(type="eat",prefab="pondfish",count=1))]
        self.assertEqual(self.run_meal(order)[0],"place")
        self.o["refueling"]=dict(targets=[dict(lit=True,prefab="campfire",distance=2)])
        self.assertIsNone(self.run_meal(order))  # original order now runnable

    def test_stale_not_spoiled_meat_only_within_reach_of_fire(self):
        self.b.update(hunger=0,sanity=24,inventory={"smallmeat":1})
        self.food.update(prefab="smallmeat",freshness="stale")
        self.assertIsNone(self.run_meal())
        self.o["refueling"]=dict(targets=[dict(lit=True,prefab="firepit",distance=2)])
        op,args=self.run_meal()
        self.assertEqual((op,args["prefab"],args["roast_nearby"]),("eat","smallmeat",True))
        self.assertIsNone(self.run_meal([dict(status="ready",target=dict(type="give_buddy",prefab="smallmeat"))]))
        self.food["freshness"]="spoiled"
        self.assertIsNone(self.run_meal())

    def test_second_cast_only_resumes_on_same_verified_pond(self):
        self.o["world"]["day"]=10
        self.o["capabilities"].append("pond_fish")
        self.o["fishing"]=dict(rod=True,ponds=[])
        plan=dict(kind="task_board",schema=2,day=10,goal="再钓一条",tasks=[
            dict(id="second",title="再钓",priority=1,target=dict(type="pond_fish",pond_guid=106157))])
        tasks=CompanionTasks()
        tasks.adopt(plan,self.o)
        _,op,args=tasks.next_action(self.o)
        self.assertEqual((op,args["reason"]),("needs_replan","pond_changed_refresh"))
        tasks.defer_task("second",args["reason"])
        self.o["fishing"]["ponds"]=[dict(guid=12,distance=2)]
        self.assertNotEqual(tasks.next_action(self.o)[1],"pond_fish")
        self.o["fishing"]["ponds"][0]["guid"]=106157
        for key,val in [("escape",True),("is_self",True)]:
            self.assertNotEqual(tasks.next_action(dict(self.o,**{key:val}))[1],"pond_fish")
        tasks.adopt(plan,self.o)
        self.assertEqual(tasks.next_action(self.o)[1:],("pond_fish",dict(pond_guid=106157)))
        tasks.defer_task("second","fishing_unsafe")
        self.assertNotEqual(tasks.next_action(self.o)[1],"pond_fish")

    def test_prior_starvation_fallback_and_movement_safety(self):
        self.b.update(hunger=0,sanity=4)
        self.assertEqual(self.run_meal()[1]["prefab"],"froglegs")
        self.o["enemies"]=[dict(hostile=True,distance=4)]
        self.assertEqual(_cooking_radius(self.o),2.5)
        self.assertIsNone(self.run_meal())
        self.o["enemies"]=[]
        self.b["inventory"]={}
        self.assertEqual(_cooking_radius(self.o),2.5)

    def test_no_phantom_handoff(self):
        peer=row("wendy",130,101)
        peer["observation"]["buddy"]["inventory"]={"smallmeat":1}
        members={"buddy4":self.guard,"buddy1":peer}
        info=trio_provisions(members,"buddy1")
        self.assertEqual(info["小妮随身肉食"],{"froglegs":1})
        self.assertFalse(info["队友持有未交接"]["buddy1"]["在交接距离"])
        peer["observation"]["buddy"]["position"]["x"]=1
        self.assertTrue(trio_provisions(members,"buddy1")["队友持有未交接"]["buddy1"]["在交接距离"])
        self.b["inventory"]["froglegs"]=2
        self.assertIsNone(trio_provisions(members,"buddy1"))

    def test_three_real_prompts_and_first_kitchen_order(self):
        from unittest.mock import patch
        from mcp_agent import external_backends
        from team_capabilities.planning.model_backend import BASE, backend_class
        from team_capabilities.runtime.buddy_config import for_roster, load_config
        from team_capabilities.camp.buddy_camp import base_plan
        from .test_squad4_handoff_and_evening import make_squad4, sync_household, recipe
        rows=make_squad4()
        del rows["buddy3"]
        for key,r in rows.items():
            obs=r["observation"]
            obs.update(host_manager=key=="buddy2",owner=dict(guid=2))
            obs["buddy"].update(guid=int(key[-1]))
        o=rows["buddy2"]["observation"]
        o["places"]=dict(home=dict(x=0,z=0),buildings=[
            dict(id="building:10",prefab="researchlab",status="observed",x=0,z=1)])
        o["recipes"]=dict(cookpot=recipe("cookpot",dict(cutstone=3,charcoal=6,twigs=6),placement=True),
                          cutstone=recipe("cutstone",dict(rocks=3),ready=True),
                          firepit=recipe("firepit",dict(rocks=12,log=2),placement=True),
                          shovel=recipe("shovel",dict(twigs=2,flint=2)))
        o["buddy"]["inventory"]=dict(rocks=11,torch=1,log=2)
        rows["buddy4"]["observation"]["buddy"]["hunger"]=16
        sync_household(rows,100)
        bp=base_plan(o,{},[],all_peers={k:rows[k] for k in ("buddy1","buddy4")})
        projects=[t["项目"] for t in bp["按序推进"]]
        self.assertEqual(projects[:2],["firepit","cookpot"])
        backend=backend_class(external_backends)("codex")
        backend.local.cfg=for_roster(load_config(BASE/"team_config.example.json"),rows)
        backend.local.world_id,backend.local.path=o["world"]["world_id"],None
        with patch("team_capabilities.planning.buddy_advisor_bridge.emit_spectator_lines"):
            for slot in rows:
                ctx=dict(members=rows,request_ids=[slot],interaction=rows[slot]["interaction"],long_term_goal="test")
                prompt=backend._build_companion_prompt(ctx,"existing")
                self.assertIn('"三人口粮"',prompt)
                self.assertIn('"三人补给路线"',prompt)
                self.assertIn('"厨房备料估算"',prompt)
                self.assertIn('"锅和石火坑合计还缺原石":10',prompt)
                if slot=="buddy2":
                    self.assertIn('"项目":"cookpot"',prompt)
