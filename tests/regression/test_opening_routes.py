import unittest
from .test_squad4_handoff_and_evening import make_squad4,sync_household
from team_capabilities.survival.buddy_evening import tent_assignments
from team_capabilities.execution.buddy_forage import Forager
from team_capabilities.camp.buddy_supply import opening_trip,opening_exchange

class Opening(unittest.TestCase):
    def setUp(self):
        self.rows=make_squad4()
        self.obs={k:r["observation"] for k,r in self.rows.items()}
        for o in self.obs.values():
            o["world"].update(day=1,phase="day",seconds_until_next_phase=140)
            o["buddy"]["inventory"]=dict(torch=1,log=2,twigs=2,cutgrass=5)
            o["equipment"]=[dict(prefab="torch",equipped=True,usable=True)]
            o["capabilities"].extend(["search","move","sleep_in_tent"])
            o["perception"]["points"]=[dict(x=3,z=3)]
            o["work_targets"]=[]
        sync_household(self.rows)

    def survey_ready(self):
        o=self.obs["buddy3"]
        o["buddy"]["inventory"]["carrot"]=2
        o["foods"]=[dict(prefab="carrot",count=2,hunger_delta=12.5,health_delta=1,sanity_delta=0)]
        o["equipment"][0]["fuel_percent"]=1
        sync_household(self.rows)
        return self.rows["buddy3"],o

    def test_scout_expands_only_after_measured_progress(self):
        row,o=self.survey_ready()
        scout=Forager("buddy3")
        for i,(day,x,expected) in enumerate(((1,-2,100),(2,-3,100),(2,-85,160),
                                             (2,-141,160),(3,-15,220),(5,-156,220))):
            o["world"]["day"]=day
            o["buddy"]["position"]["x"]=x
            t=scout.patch(row,100+30*i)["tasks"][0]
            self.assertEqual(t["title"],f"沿岸远探·{expected}")
            self.assertEqual(t["target"],dict(type="explore",cells=6,stop_on_products=["goldnugget","flint"]))
        o["world"]["world_id"]=row["household"]["world_id"]="new-world"
        o["buddy"]["position"]["x"]=-4
        t=scout.patch(row,400)["tasks"][0]
        self.assertEqual(t["title"],"沿岸远探·100")

    def test_scout_stands_down_for_supply_threat_and_orders(self):
        from team_capabilities.camp.buddy_supply import survey_radius
        row,o=self.survey_ready()
        for obj,key,value in ((o["world"],"phase","dusk"),(o["world"],"day",6),
                (o["buddy"],"health",20),(o["buddy"],"hunger",75),(o["buddy"],"sanity",20),
                (o["equipment"][0],"fuel_percent",.48),(o,"foods",[]),(o["foods"][0],"health_delta",-1),
                (o["perception"],"hazards",[dict(kind="hostile")]),(row["interaction"],"instruction","回家"),
                (o["buddy"]["inventory"],"goldnugget",1),(o["world"],"seconds_until_next_phase",42)):
            old=obj.get(key)
            obj[key]=value
            self.assertFalse(survey_radius(row,"buddy3",(),150),key)
            if old is None:obj.pop(key)
            else:obj[key]=old
        self.assertFalse(survey_radius(row,"buddy3",("explore",),100))
        self.assertEqual(survey_radius(row,"buddy3",(),0),100)

    def test_scout_takes_first_gold_home(self):
        row,o=self.survey_ready()
        o["buddy"]["position"]["x"]=-84
        o["buddy"]["inventory"]["goldnugget"]=1
        sync_household(self.rows)
        t=Forager("buddy3").patch(row,100)["tasks"][0]
        self.assertEqual(t["target"]["type"],"return_home")

    def test_guard_gets_froglegs_with_a_working_fire(self):
        src,dst=self.obs["buddy1"],self.obs["buddy4"]
        src["buddy"]["inventory"]["froglegs"]=1
        src["foods"]=[dict(prefab="froglegs",count=1,hunger_delta=12.5,health_delta=0,sanity_delta=-10)]
        dst["buddy"].update(hunger=50,prefab="wathgrithr",position=dict(x=1,z=0))
        dst["refueling"]=dict(targets=[dict(lit=True,distance=2,prefab="campfire")])
        sync_household(self.rows)
        self.assertEqual(opening_exchange(self.rows),{"buddy1":dict(type="give_buddy",prefab="froglegs",count=1,target_buddy_id="buddy4")})
        dst["refueling"]["targets"][0]["lit"]=False
        self.assertFalse(opening_exchange(self.rows))

    def test_manager_can_scout_gold_with_actual_pick(self):
        o=self.obs["buddy2"]
        o["world"]["day"]=2
        o["capabilities"]+=["work","equip"]
        o["equipment"].append(dict(prefab="pickaxe",usable=True,guid=12,tools=["MINE"]))
        self.assertEqual(opening_trip(self.rows["buddy2"],"buddy2",(),0)["stop_on_products"],["goldnugget"])

    def test_local_work_sweeps_use_only_nearby_matching_drops(self):
        from executor.team_runner import nearby_loot
        import time
        o=self.obs["buddy2"]
        o["buddy"].update(position=dict(x=0,z=0),health=80,hunger=70,prefab="wathgrithr")
        o["nearby"]=[dict(guid=g,product=p,x=x,z=0,kind="pickup",distance=x)
                     for g,p,x in [(10,"goldnugget",1),(11,"log",2),(12,"log",7),(13,"meat",4),(14,"monstermeat",1)]]
        sweep=dict(work="CHOP",x=0,z=0,world="w",until=time.monotonic()+20,left=4,seen=set())
        self.assertEqual(nearby_loot(o,sweep),11)
        sweep["seen"].add(11)
        self.assertIsNone(nearby_loot(o,sweep))
        self.assertEqual(nearby_loot(o,None),13)
        sweep["work"]="MINE"
        self.assertEqual(nearby_loot(o,sweep),10)
        o["escape"]={"status":"escaping"}
        self.assertIsNone(nearby_loot(o,sweep))
        self.assertIsNone(nearby_loot(o,None))

    def test_collect_ore_near_safe_rock_only(self):
        from executor.team_runner import nearby_loot
        import time
        o=self.obs["buddy2"]
        o["buddy"].update(position=dict(x=0,z=0),health=80,hunger=70)
        def ore(g,p,x):
            return dict(guid=g,product=p,x=x,z=0,kind="pickup",distance=abs(x))
        o["nearby"]=[ore(11,"flint",-2),ore(12,"goldnugget",3),ore(13,"nitre",-3),ore(14,"goldnugget",-8)]
        sweep=dict(x=0,z=0,world="w",until=time.monotonic()+20,left=10,seen=set())
        self.assertEqual(nearby_loot(o,sweep),12)
        o["perception"]["hazards"]=[dict(kind="hostile",prefab="tallbirdnest",x=9,z=0,radius=8)]
        self.assertEqual(nearby_loot(o,sweep),11)
        sweep["seen"].add(11)
        self.assertEqual(nearby_loot(o,sweep),13)
        o["nearby"][2]["can_take"]=False
        self.assertIsNone(nearby_loot(o,sweep))
        sweep["seen"].clear()
        o["escape"]=True
        self.assertIsNone(nearby_loot(o,sweep))

    def test_enemy_retry_escalates_and_expires(self):
        from unittest.mock import patch
        from executor.team_runner import TeamRunner
        host=TeamRunner(None)
        world=host.world_graph.world_id="foo"
        for now,delay in [(0,15),(16,30),(47,60),(300,15)]:
            with patch("executor.team_runner.time.monotonic",return_value=now):
                self.assertTrue(host.claim("buddy1",5))
                host.claims[5].update(op="work",action_id="mining")
                host.finish_claim("buddy1","mining",dict(reason="enemy_targeting"))
                self.assertEqual(host.unsafe_nodes[(world,5)],now+delay)

    def test_ore_scout_does_not_stop_for_every_berry(self):
        o=self.obs["buddy3"]
        o["capabilities"]+=["work","equip"]
        o["equipment"].append(dict(prefab="pickaxe",usable=True,guid=12,tools=["MINE"]))
        row=self.rows["buddy3"]
        self.assertEqual(opening_trip(row,"buddy3",(),0)["stop_on_products"],["goldnugget"])
        self.assertIsNone(opening_trip(row,"buddy3",(),2))
        o["equipment"][-1]["usable"]=False
        self.assertGreater(len(opening_trip(row,"buddy3",(),0)["stop_on_products"]),1)

    def test_surface_prefers_ore_over_incidental_forest_rock_and_grass_for_dung(self):
        from executor.companion_search import ResourceSearch
        o=self.obs["buddy3"]
        o["buddy"]["position"]=dict(x=0,z=0)
        o["world"]["day"]=6
        o["equipment"].append(dict(prefab="pickaxe",usable=True,guid=12,tools=["MINE"]))
        o["perception"]=dict(cell_size=4,tile_ids={"ROCKY":301,"FOREST":307,"SAVANNA":315},
            cells=[dict(gx=i,gz=0,land=True,room_type="BGForest" if i<0 else "START",
                        tile=307 if i<0 else 301) for i in (-1,0,1)],
            points=[dict(id=str(i),x=i*4,z=0) for i in (-1,1)])
        def pick(p):
            return ResourceSearch().select_explore(o,stop_on_products=[p])["x"]
        self.assertEqual(pick("goldnugget"),4)
        o["perception"]["cells"][-1]["tile"]=315
        self.assertEqual(pick("poop"),4)
        o["equipment"].append(dict(prefab="axe",usable=True,guid=13,tools=["CHOP"]))
        self.assertEqual(pick("log"),-4)
        o["perception"]["points"].pop()
        self.assertEqual(pick("poop"),-4)

    def test_guard_collects_visible_meat_but_does_not_eat_unsafe_food(self):
        from team_capabilities.execution.buddy_forage import choose
        o=self.obs["buddy4"]
        o["foods"]=[]
        o["capabilities"].append("eat")
        o["nearby"]=[dict(kind="pickup",product="smallmeat",distance=3,guid=199,x=3,z=2)]
        self.assertEqual(choose(o,[],False),dict(type="inventory",prefab="smallmeat",count=1,allow_search=False))
        o["perception"]["hazards"]=[dict(x=2,z=2,radius=3)]
        self.assertIsNone(choose(o,[],False))
        o["perception"]["hazards"]=[]
        o["buddy"]["inventory"]["smallmeat"]=1
        o["foods"]=[dict(prefab="smallmeat",count=1,hunger_delta=12.5,health_delta=0,sanity_delta=-10)]
        self.assertIsNone(choose(o,[],False))

    def test_enemy_interrupted_resource_is_shared_without_blocking_all_carrots(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import AsyncMock,patch
        from executor.team_runner import ActorClient,TeamRunner
        obs=self.obs["buddy3"]
        obs["nearby"]=[dict(guid=i,product="carrot") for i in (111432,111433)]
        packet=SimpleNamespace(is_error=False,structured_content={"state":{"companion":obs}})
        host=TeamRunner(SimpleNamespace(call_tool=AsyncMock(return_value=packet)))
        world=host.world_graph.world_id=obs["world"]["world_id"]
        with patch("executor.team_runner.time.monotonic",return_value=1):
            self.assertTrue(host.claim("buddy1",111432))
            host.claims[111432].update(op="collect",action_id="first")
            host.finish_claim("buddy1","first",dict(status="interrupted",reason="enemy_targeting"))
            self.assertFalse(host.claim("buddy1",111432))
            self.assertFalse(host.claim("buddy2",111432))
            observed=asyncio.run(ActorClient(host,"buddy3").call_tool("buddy_observe",{})).structured_content["state"]["companion"]
            self.assertEqual([x["guid"] for x in observed["nearby"]],[111433])
            self.assertNotIn("carrot",observed["_team_claimed_products"])
            self.assertFalse(host.unsafe_guids("different_world"))
            self.assertEqual(len(obs["nearby"]),2)
        with patch("executor.team_runner.time.monotonic",return_value=92):
            self.assertTrue(host.claim("buddy1",111432))
            self.assertFalse(host.unsafe_guids(world))

    def test_guard_keeps_searching_for_meat_when_light_is_adequate(self):
        o=self.obs["buddy4"]
        o["buddy"].update(prefab="wathgrithr",inventory={"torch":1},hunger=46,hunger_max=120)
        o["equipment"][0]["fuel_percent"]=.55
        o["nearby"]=[];o["foods"]=[]
        o.setdefault("recipes",{})["torch"]=dict(product="torch",supported=True,ready=False)
        sync_household(self.rows)
        t=Forager("buddy4").patch(self.rows["buddy4"],100)["tasks"][0]["target"]
        self.assertIn("froglegs",t["stop_on_products"])

    def test_pick_before_duplicate_axe(self):
        from team_capabilities.camp.buddy_supply import trail_stop
        from team_capabilities.execution.buddy_craft_guard import check_craft
        o=self.obs["buddy3"]
        o["buddy"]["inventory"].update(flint=2)
        o["equipment"][0]["fuel_percent"]=1
        o["capabilities"]+=["work","equip","craft","collect"]
        o["nearby"]=[]
        o.setdefault("recipes",{})["pickaxe"]=dict(product="pickaxe",ready=True,supported=True)
        self.obs["buddy1"]["buddy"]["inventory"]["axe"]=1
        sync_household(self.rows)
        row=self.rows["buddy3"]
        self.assertEqual(trail_stop(row,"buddy3",())["recipe_id"],"pickaxe")
        self.assertIsNone(trail_stop(row,"buddy3",("craft",)))
        plan=dict(tasks=[dict(id="duplicate",target=dict(type="inventory",recipe_id="axe",prefab="axe",count=1))])
        with self.assertRaisesRegex(ValueError,"鹤嘴锄"):check_craft(plan,row)
        row["interaction"]["instruction"]="做斧头"
        check_craft(plan,row)
        row["interaction"]["instruction"]=None
        self.obs["buddy2"]["buddy"]["inventory"]["pickaxe"]=1
        sync_household(self.rows)
        check_craft(plan,row)
        self.assertIsNone(trail_stop(row,"buddy3",()))

    def test_opening14_guard_needs_grass_before_second_night(self):
        row=self.rows["buddy4"];o=self.obs["buddy4"]
        o["world"].update(day=2,phase="day",seconds_until_next_phase=150)
        o["buddy"].update(prefab="wathgrithr",inventory={"torch":1,"twigs":3},hunger=46,hunger_max=120)
        o["equipment"][0]["fuel_percent"]=.20
        o["nearby"]=[];o["foods"]=[]
        o.setdefault("recipes",{})["torch"]=dict(product="torch",supported=True,ready=False)
        sync_household(self.rows)
        plan=Forager("buddy4").patch(row,100)
        self.assertEqual(plan["tasks"][0]["target"],dict(type="inventory",prefab="cutgrass",count=2,allow_search=True))
        o["nearby"]=[dict(product="smallmeat",kind="pickup",prefab="smallmeat",distance=3,x=3,z=0,guid=7)]
        action=Forager("buddy4").patch(row,100)["tasks"][0]["target"]
        self.assertEqual(action["prefab"],"smallmeat")

    def test_opening15_miner_stops_for_food_then_works_safe_visible_ore(self):
        o=self.obs["buddy3"];row=self.rows["buddy3"]
        o["buddy"].update(hunger=70,hunger_max=150,position=dict(x=-80,z=0))
        o["world"].update(phase="dusk",day=4,seconds_until_next_phase=110)
        o["equipment"][0]["fuel_percent"]=.99
        o["equipment"].append(dict(guid=33,prefab="pickaxe",usable=True,tools=["MINE"]))
        o["capabilities"]+=["work","equip"]
        o["work_targets"]=[dict(guid=42,prefab="rock2",work="MINE",distance=5,products=["goldnugget","rocks"])]
        o["nearby"]=[dict(guid=21,product="berries",kind="pick",distance=4,x=-84,z=0)]
        def get():
            patch=Forager("buddy3").patch(row,100)
            return patch["tasks"][0]["target"] if patch else {}
        self.assertEqual(get().get("prefab"),"berries")
        o["nearby"]=[]
        self.assertEqual(get().get("source_prefabs"),["rock2"])
        o["buddy"]["hunger"]=9
        self.assertNotEqual(get().get("prefab"),"goldnugget")
        o["buddy"]["hunger"]=95
        o["enemies"]=[dict(hostile=True,distance=5)]
        self.assertNotEqual(get().get("prefab"),"goldnugget")

    def test_opening15_share_safe_extra_ration_before_departure(self):
        src,dst=self.obs["buddy1"],self.obs["buddy4"]
        src["buddy"]["inventory"]["cookedsmallmeat"]=2
        src["foods"]=[dict(prefab="cookedsmallmeat",count=2,hunger_delta=12.5,health_delta=1,sanity_delta=0)]
        dst["buddy"].update(prefab="wathgrithr",hunger=42,hunger_max=120,position=dict(x=1,z=0))
        sync_household(self.rows)
        self.assertEqual(opening_exchange(self.rows),{"buddy1":dict(type="give_buddy",target_buddy_id="buddy4",prefab="cookedsmallmeat",count=1)})
        src["buddy"]["inventory"]["cookedsmallmeat"]=1
        src["foods"][0]["count"]=1
        sync_household(self.rows)
        self.assertFalse(opening_exchange(self.rows))

    def test_opening15_guard_passes_plant_and_takes_nearby_meat(self):
        o=self.obs["buddy4"];row=self.rows["buddy4"]
        o["buddy"].update(prefab="wathgrithr",hunger=101,hunger_max=120,position=dict(x=0,z=-23))
        o["equipment"][0]["fuel_percent"]=1
        o["nearby"]=[dict(guid=21,product="berries",kind="pick",distance=1,x=0,z=-24),
                     dict(guid=22,product="smallmeat",kind="pickup",distance=6,x=0,z=-29)]
        t=Forager("buddy4").patch(row,100)["tasks"][0]["target"]
        self.assertEqual(t,dict(type="inventory",prefab="smallmeat",count=1,allow_search=False))
        o["nearby"].pop()
        self.assertNotEqual((opening_trip(row,"buddy4",(),0) or {}).get("prefab"),"berries")

    def test_opening15_reserve_two_rations_not_entire_patch(self):
        from team_capabilities.camp.buddy_supply import trail_stop
        o=self.obs["buddy1"];row=self.rows["buddy1"]
        o["buddy"].update(hunger=133,hunger_max=150,position=dict(x=22,z=0))
        o["equipment"][0]["fuel_percent"]=1
        o["nearby"]=[dict(guid=21,product="berries",kind="pick",distance=3,x=25,z=0)]
        o["buddy"]["inventory"]["berries"]=1
        self.assertEqual(trail_stop(row,"buddy1",())["count"],2)
        o["buddy"]["inventory"]["carrot"]=1
        self.assertIsNone(trail_stop(row,"buddy1",()))

    def test_dusk_food_search_runs_once_with_light_even_after_daytime_budget(self):
        row=self.rows['buddy3'];o=self.obs['buddy3']
        o['buddy'].update(hunger=45,hunger_max=150,position=dict(x=-21,z=0))
        o["equipment"][0]["fuel_percent"]=.99
        o["world"].update(phase="dusk",day=4,seconds_until_next_phase=104)
        f=Forager("buddy3")
        f.patch(row,90)
        f.search_count=4
        t=f.patch(row,100)["tasks"][0]["target"]
        self.assertEqual((t["type"],t["cells"],t["direction"]),("explore",4,"west"))
        self.assertIn("carrot",t["stop_on_products"])
        self.assertNotIn("goldnugget",t["stop_on_products"])
        f.dusk_food_day=4
        self.assertFalse(f.patch(row,120))
        for key,val in (("seconds_until_next_phase",40),("israining",True),("phase","night")):
            before=o["world"].get(key)
            o["world"][key]=val
            self.assertFalse(Forager("buddy3").patch(row,100))
            o["world"][key]=before

    def test_feed_miner_and_check_for_ore_on_same_route(self):
        row=self.rows["buddy1"];o=self.obs["buddy1"]
        o["buddy"].update(hunger=71,hunger_max=150,position=dict(x=36,z=0))
        o["world"].update(day=2,phase="day",seconds_until_next_phase=150)
        o["equipment"][0]["fuel_percent"]=.99
        o["capabilities"]+=["work","equip"]
        o["equipment"].append(dict(prefab="pickaxe",usable=True,guid=12,tools=["MINE"]))
        t=Forager("buddy1").patch(row,100)["tasks"][0]["target"]
        self.assertIn("goldnugget",t["stop_on_products"])
        self.assertIn("carrot",t["stop_on_products"])
        self.assertEqual(t["direction"],"east")
        o["buddy"]["hunger"]=25
        t=Forager("buddy1").patch(row,100)["tasks"][0]["target"]
        self.assertNotIn("goldnugget",t["stop_on_products"])

    def test_opening14_first_pickaxe_was_made_at_dusk(self):
        from team_capabilities.camp.buddy_supply import field_night
        for slot in ("buddy1","buddy3"):
            row=self.rows[slot];o=self.obs[slot]
            o["world"].update(phase="dusk",seconds_until_next_phase=104)
            o["buddy"].update(hunger=100,hunger_max=150,position=dict(x=40,z=0))
            o["equipment"][0]["fuel_percent"]=.99
            o["capabilities"]+=["work","equip"]
            o["equipment"].append(dict(prefab="pickaxe",usable=True,guid=19,tools=["MINE"]))
            self.assertTrue(field_night(row))
            trip=opening_trip(row,slot,(),0)
            self.assertEqual((trip or {}).get("stop_on_products"),["goldnugget"])
            # Exercise the live task validator, not just the proposal.
            accepted=Forager(slot).patch(row,100)
            self.assertEqual(accepted["tasks"][0]["target"],trip)
            o["world"].update(seconds_until_next_phase=29)
            self.assertNotEqual((opening_trip(row,slot,(),0) or {}).get("type"),"explore")
            o["world"].update(seconds_until_next_phase=104,israining=True)
            self.assertNotEqual((opening_trip(row,slot,(),0) or {}).get("type"),"explore")

    def test_opening14_remote_food_is_claimed_only_after_dispatch(self):
        from executor.companion_search import ResourceSearch
        now=[1]
        a=ResourceSearch(clock=lambda:now[0])
        a.graph.clock=lambda:now[0]
        b=ResourceSearch(clock=lambda:now[0],graph=a.graph)
        o=self.obs["buddy1"]
        o["buddy_id"]="buddy1"
        o["buddy"]["position"]=dict(x=-188,z=-376)
        o["nearby"]=[]
        o["perception"]=dict(cell_size=4,cells=[dict(gx=i,gz=-94,land=True) for i in range(-48,-37)],
            points=[dict(id=str(i),x=4*i,z=-376) for i in (-44,-48)])
        o2=dict(o,buddy_id="buddy3")
        a.observe(o);b.observe(o2)
        a.sources[99]=dict(x=-152,z=-376,guid=99,product="carrot",seen_at=1,available=True)
        leg=a.select_known("carrot",o)
        self.assertTrue(leg)
        self.assertTrue(b.select_known("carrot",o2))
        a.start_leg("carrot",dict(point_id=leg["id"],x=leg["x"],z=leg["z"],products=["carrot"]))
        self.assertIsNone(b.select_known("carrot",o2))
        self.assertTrue(a._matching_memory("carrot",o))
        now[0]+=15
        self.assertTrue(b.select_known("carrot",o2))

    def test_opening14_avoid_duplicating_recent_food_route(self):
        from executor.companion_search import ResourceSearch
        a=ResourceSearch();b=ResourceSearch(graph=a.graph)
        o=self.obs["buddy1"]
        o["buddy_id"]="buddy1"
        o["perception"]=dict(cell_size=4,cells=[],points=[])
        a.observe(o);b.observe(dict(o,buddy_id="buddy3"))
        # Six actual shared day-three points. Keep a narrow corridor available.
        for x,z in [(-176,-364),(-164,-352),(-164,-336),(-164,-328),(-176,-316),(-188,-304)]:
            a.start_leg("food",dict(point_id=str((x,z)),x=x,z=z,products=["carrot"]))
            a.result("completed","search_leg_arrived")
            points={1:dict(x=x,z=z),2:dict(x=x-28,z=z)}
            scores=b._leg_costs(points,None,directed=True,products=["carrot"])
            self.assertGreater(scores[1],scores[2])
            self.assertEqual(len(b._leg_costs({1:points[1]},None,products=["carrot"])),1)
            self.assertEqual(b._leg_costs(points,None,directed=True,products=["goldnugget"])[1],0)

    def test_aji_day_three_berry_loop_prefers_an_offered_exit(self):
        from executor.companion_search import ResourceSearch
        now=[1]
        search=ResourceSearch(clock=lambda:now[0])
        o=self.obs["buddy3"]
        # Actual six consecutive destinations, run 13. No map data is injected
        # outside the current scan. Both choices are supplied by the fixture.
        trail=[(-276,52),(-276,56),(-280,56),(-284,56),(-288,56),(-288,52)]
        o["buddy"]["position"]=dict(x=-288,z=52)
        o["perception"]=dict(cell_size=4,cells=[dict(gx=i,gz=13,land=True) for i in range(-76,-69)],
            points=[dict(id=str(i),x=4*i,z=52) for i in (-71,-76)])
        search.observe(o)
        for x,z in trail:
            search.start_leg("berry",dict(point_id=f"{x//4}:{z//4}",x=x,z=z,products=["berries"]))
            search.result("completed","search_leg_arrived")
            now[0]+=1
        result=search.select_explore(o,stop_on_products=["berries","carrot"])
        self.assertEqual(result["x"],-304)
        self.assertEqual(search.strategy,"leave_scanned_patch")
        search.select_explore(o,stop_on_products=["berries"],direction="east")
        self.assertNotEqual(search.strategy,"leave_scanned_patch")
        self.assertNotEqual(search.select("goldnugget",o),None)
        self.assertNotEqual(search.strategy,"leave_scanned_patch")
        now[0]=100
        search.select("berries",o)
        self.assertNotEqual(search.strategy,"leave_scanned_patch")
        o["world"]["world_id"]="other"
        search.observe(o)
        self.assertFalse(search.probes)

    def test_long_autumn_dusk_budget_and_hazard(self):
        row=self.rows["buddy1"];o=self.obs["buddy1"]
        o["buddy"]["position"]=dict(x=22,z=0)
        o["equipment"][0]["fuel_percent"]=.55
        o["world"].update(day=4,phase="dusk",seconds_until_next_phase=90)
        o["nearby"]=[dict(kind="pick",guid=55,product="twigs",prefab="sapling",distance=3,x=25,z=0)]
        self.assertEqual(opening_trip(row,"buddy1",(),0)["prefab"],"twigs")
        o["world"]["seconds_until_next_phase"]=34
        self.assertEqual(opening_trip(row,"buddy1",(),0)["type"],"return_home")
        o["enemies"]=[dict(distance=3,hostile=True)]
        self.assertIsNone(opening_trip(row,"buddy1",(),0))

    def test_plant_stockpile_before_manure(self):
        from team_capabilities.camp.buddy_supply import nursery_trip
        r=self.rows["buddy3"];o=self.obs["buddy3"]
        o["capabilities"]+=["craft","work","equip"]
        o["buddy"]["inventory"]["twigs"]=5
        o["recipes"]={"shovel":{"ready":True}}
        self.assertIsNone(nursery_trip(r,"buddy3",(),False,0))
        self.assertEqual(nursery_trip(r,"buddy3",(),True,0)["recipe_id"],"shovel")
        o["buddy"]["position"]=dict(x=25,z=0)
        o["equipment"].append(dict(prefab="shovel",guid=12,tools=["DIG"],usable=True))
        for plant,p in (("grass","cutgrass"),("sapling","twigs")):
            o["work_targets"]=[dict(prefab=plant,guid=i,work="DIG",products=["dug_"+plant],
                                    distance=i,x=25+i,z=0) for i in (1,2)]
            o["nearby"]=[dict(kind="pick",guid=1,product=p,distance=1,x=26,z=0)]
            self.assertEqual(nursery_trip(r,"buddy3",(),True,0)["prefab"],p)
            o["nearby"]=[]
            self.assertEqual(nursery_trip(r,"buddy3",(),True,0)["prefab"],"dug_"+plant)
            o["work_targets"].pop()
            self.assertIsNone(nursery_trip(r,"buddy3",(),True,0))

    def test_safe_pickup_manure_and_avoid_aggressive_herd(self):
        from team_capabilities.camp.buddy_supply import nursery_trip
        r=self.rows["buddy1"];o=self.obs["buddy1"]
        o["nearby"]=[dict(kind="pickup",guid=10,product="poop",distance=2,x=4,z=0)]
        self.assertEqual(nursery_trip(r,"buddy1",(),True,0)["prefab"],"poop")
        o["perception"]["hazards"]=[dict(x=3,z=0,radius=8)]
        self.assertIsNone(nursery_trip(r,"buddy1",(),True,0))

    def test_camp_meals_respect_diet_and_player_jobs(self):
        for slot in ("buddy1","buddy4"):
            o=self.obs[slot];r=self.rows[slot]
            o["buddy"]["hunger"]=.70*o["buddy"]["hunger_max"]
            o["buddy"]["inventory"]["carrot"]=3
            o["foods"]=[dict(prefab="carrot",count=3,hunger_delta=12.5,health_delta=1,sanity_delta=0)]
            o["capabilities"].append("eat")
            for phase in ("day","dusk","night"):
                o["world"]["phase"]=phase
                plan=Forager(slot).patch(r,100) or {}
                target=(plan.get("tasks") or [{}])[0].get("target",{})
                self.assertEqual(target.get("type")=="eat",slot=="buddy1")
            r["interaction"]["instruction"]="跟随"
            self.assertIsNone(Forager(slot).patch(r,100))

    def test_four_lanes_and_mixed_pickups(self):
        for i,direction in enumerate(("east","north","west","south"),1):
            slot=f"buddy{i}"
            r=self.rows[slot]
            target=opening_trip(r,slot,(),0)
            self.assertEqual(target["direction"],direction)
            self.assertGreater(len(target["stop_on_products"]),1)
            p=Forager(slot).patch(r,100)
            self.assertEqual(p["tasks"][0]["target"],target)
        o=self.obs["buddy1"]
        o["nearby"]=[dict(prefab=p,product=p,kind="pickup",x=x,z=0,distance=abs(x-2),guid=i)
                     for i,(p,x) in enumerate((("rocks",-3),("silk",9),("berries",6)),1)]
        row=self.rows["buddy1"]
        self.assertEqual(opening_trip(row,"buddy1",(),0)["prefab"],"berries")
        row["unsafe_products"]=["berries"]
        self.assertEqual(opening_trip(row,"buddy1",(),0)["prefab"],"silk")
        row["interaction"]["instruction"]="跟随"
        self.assertIsNone(opening_trip(row,"buddy1",(),0))

    def test_portal_is_home_even_before_construction(self):
        o=self.obs["buddy2"]
        o["places"]["home"].update(prefab="multiplayer_portal",x=0,z=0)
        o["buddy"]["position"].update(x=0,z=12)
        o["recipes"]={"firepit":{"ready":True}}
        self.assertEqual(opening_trip(self.rows["buddy2"],"buddy2",(),0)["type"],"return_home")
        o["places"]["buildings"]=[dict(prefab="firepit",status="observed",x=4,z=0)]
        self.assertNotEqual((opening_trip(self.rows["buddy2"],"buddy2",(),0) or {}).get("type"),"return_home")

    def test_camping_all_four_needs_fuel_and_food_no_night_search(self):
        from team_capabilities.camp.buddy_supply import field_night
        for k,o in self.obs.items():
            row=self.rows[k]
            o["buddy"]["position"].update(x=23)
            o["world"].update(day=3,phase="dusk",seconds_until_next_phase=75)
            o["equipment"][0]["fuel_percent"]=.94
            self.assertTrue(field_night(row))
            self.assertIsNone(opening_trip(row,k,(),0))
            o["world"]["phase"]="night"
            self.assertIsNone(opening_trip(row,k,(),0))
            o["equipment"][0]["equipped"]=False
            self.assertFalse(field_night(row))
            o["world"].update(phase="dusk",day=4)
            self.assertFalse(field_night(row))
            o["world"]["day"]=2
            o["equipment"][0]["fuel_percent"]=.14
            self.assertFalse(field_night(row))
            o["equipment"][0]["fuel_percent"]=.98
            o["buddy"]["hunger"]=10
            self.assertFalse(field_night(row))

    def test_two_nearly_spent_torches_are_not_a_full_night(self):
        from team_capabilities.survival.buddy_evening import torch_reserve
        from team_capabilities.execution.buddy_forage import need_light_supplies
        from team_capabilities.camp.buddy_supply import field_night
        o=self.obs["buddy2"]
        o["world"].update(day=3,phase="dusk")
        o["buddy"]["inventory"]=dict(torch=2,log=6,cutgrass=1,twigs=1)
        o["equipment"]=[dict(prefab="torch",guid=1,usable=True,fuel_percent=.19),
                         dict(prefab="torch",guid=2,usable=True,fuel_percent=.20)]
        self.assertAlmostEqual(torch_reserve(o),.39)
        self.assertFalse(field_night(self.rows["buddy2"]))
        self.assertTrue(need_light_supplies(o))
        o["equipment"][1]["fuel_percent"]=.72
        self.assertTrue(field_night(self.rows["buddy2"]))
        self.assertFalse(need_light_supplies(o))
        o["equipment"][1]["guid"]=1
        self.assertFalse(field_night(self.rows["buddy2"]))

    def test_stock_advice_does_not_recall_safe_campers(self):
        from team_capabilities.camp.buddy_supply import supply_hint,reserve_hint
        row=self.rows["buddy3"]
        o=self.obs["buddy3"]
        o["buddy"]["position"].update(x=-35)
        o["equipment"][0]["fuel_percent"]=.98
        row["household"]["stockpile"]={"待补":{"goldnugget":1}}
        o["world"].update(day=1,phase="day",seconds_until_next_phase=63)
        self.assertIn("露宿",reserve_hint(row,"buddy3")["提示"])
        o["world"].update(phase="dusk")
        self.assertNotIn("返家",supply_hint(row,{"goldnugget":1},slot="buddy3")["提示"])
        o["equipment"][0]["fuel_percent"]=.16
        self.assertIn("备光",supply_hint(row,{"goldnugget":1},slot="buddy3")["提示"])

    def test_first_gold_priority_delivery_and_handoff(self):
        o=self.obs["buddy3"]
        r=self.rows["buddy3"]
        o["nearby"]=[dict(prefab=p,product=p,kind="pickup",guid=i,x=-d,z=0,distance=d)
                     for i,(p,d) in enumerate((("twigs",1),("goldnugget",10)),1)]
        self.assertEqual(opening_trip(r,"buddy3",(),0)["prefab"],"goldnugget")
        o["buddy"]["inventory"]["goldnugget"]=1
        o["buddy"]["position"].update(x=-18)
        sync_household(self.rows)
        self.assertEqual(opening_trip(r,"buddy3",(),0)["type"],"return_home")
        o["buddy"]["position"].update(x=2)
        sync_household(self.rows)
        self.assertEqual(opening_exchange(self.rows),{"buddy3":dict(type="give_buddy",prefab="goldnugget",count=1,target_buddy_id="buddy2")})

    def test_visible_gold_vein_and_actual_pickaxe(self):
        o=self.obs["buddy3"]
        o["capabilities"].extend(["work","equip"])
        o["work_targets"]=[dict(guid=42,prefab="rock2",work="MINE",distance=5,products=["goldnugget","rocks"])]
        o["equipment"].append(dict(guid=47,prefab="pickaxe",usable=True,tools=["MINE"]))
        row=self.rows["buddy3"]
        target=opening_trip(row,"buddy3",(),0)
        self.assertEqual(target["prefab"],"goldnugget")
        self.assertEqual(target["source_prefabs"],["rock2"])
        self.assertFalse(target["allow_search"])

    def test_dusk_return_and_night_exchange(self):
        o=self.obs["buddy1"]
        o["buddy"]["position"].update(x=23)
        o["world"].update(phase="dusk",seconds_until_next_phase=75)
        self.assertEqual(opening_trip(self.rows["buddy1"],"buddy1",(),0)["type"],"return_home")
        o["buddy"]["position"].update(x=2)
        for v in self.obs.values():v["world"]["phase"]="night"
        o["buddy"]["inventory"]["log"]=9
        sync_household(self.rows)
        gifts=opening_exchange(self.rows)
        self.assertEqual(gifts,{"buddy1":dict(type="give_buddy",target_buddy_id="buddy2",prefab="log",count=4)})
        self.rows["buddy1"]["household"]["camp_exchange"]=gifts
        plan=Forager("buddy1").patch(self.rows["buddy1"],25)
        self.assertEqual(plan["tasks"][0]["target"],gifts["buddy1"])
        self.obs["buddy2"]["equipment"]=[]
        self.assertFalse(opening_exchange(self.rows))
        o["world"]["day"]=5
        self.assertIsNone(opening_trip(self.rows["buddy1"],"buddy1",(),0))

    def test_tents_only_at_dusk_or_lit_night_no_insomniac_and_no_double_booking(self):
        for v in self.obs.values():
            v["buddy"]["sanity"]=60
            v["structures"]=[dict(guid=12+i,prefab="tent",x=i,z=0) for i in range(3)]
        cfg={"buddies":{}}
        self.assertEqual(tent_assignments(self.rows,cfg),{})
        for v in self.obs.values():v["world"]["phase"]="dusk"
        beds=tent_assignments(self.rows,cfg)
        self.assertEqual(beds,{"buddy1":12,"buddy3":13,"buddy4":14})
        for slot,bed in beds.items():
            self.rows[slot]["household"]["tent_assignments"]=beds
            plan=Forager(slot).patch(self.rows[slot],100)
            self.assertEqual(plan["tasks"][0]["target"]["target_guid"],bed)
        cfg["buddies"]={"buddy1":{"tent_number":3},"buddy4":{"tent_number":1}}
        self.assertEqual(tent_assignments(self.rows,cfg),{"buddy1":14,"buddy3":13,"buddy4":12})
        for v in self.obs.values():v["structures"]=v["structures"][:1]
        self.obs["buddy4"]["buddy"]["health"]=35
        self.assertEqual(tent_assignments(self.rows,cfg),{"buddy4":12})
        self.rows["buddy1"]["current_task_board"]["tasks"]=[dict(status="in_progress",target=dict(type="sleep_in_tent",target_guid=12))]
        self.assertEqual(tent_assignments(self.rows,cfg),{"buddy1":12})
