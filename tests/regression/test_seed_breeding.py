import tempfile
import unittest
from pathlib import Path

from executor.companion_tasks import validate_target
from executor.pond_sites import pond_sites
from executor.world_graph import WorldGraph
from team_capabilities.camp.buddy_camp_dispatch import CampDispatch
from team_capabilities.expedition.buddy_ponds import _sites
from team_capabilities.food.buddy_fields import field_plan
from team_capabilities.runtime.buddy_config import for_roster, load_config, restricted_actions_for
from team_capabilities.voice.speech_cost import usage_cost, SpeechMeter
from . import test_squad4_handoff_and_evening as squad


class Trials(unittest.TestCase):
    def setUp(self):
        self.rows = squad.make_squad4()
        for r in self.rows.values():
            a = r["observation"]
            a["world"]["day"]=1
            a["buddy"]["inventory"]={"meatballs":2}
            a["foods"]=[dict(prefab="meatballs",hunger_delta=62,health_delta=3,sanity_delta=5)]
            a["capabilities"]+=["farm_plot","use_inventory_item","equip","cook_meal"]
        for row in self.rows.values():
            obs = row["observation"]
            obs.update(host_manager=obs["buddy_id"]=="buddy2", owner=dict(guid=22))
            obs["buddy"]["guid"]=20+int(obs["buddy_id"][-1])
        self.o=self.rows["buddy2"]["observation"]
        self.bag=self.o["buddy"]["inventory"]
        self.f=self.o["farm"]
        self.f.update(has_field=True,fields=1,plowing=False,options=[],plants=0)
        self.cfg=for_roster(load_config(Path(__file__).resolve().parents[2]/"team_config.example.json"),self.rows)
        self.limits={s:restricted_actions_for(s,self.cfg) for s in self.rows}

    def orders(self):
        squad.sync_household(self.rows)
        c=CampDispatch()
        c.plan(self.rows,100,self.limits,cfg=self.cfg)
        return {k:c.board(k,self.rows[k])["tasks"][0]["target"] for k in c.orders}

    def test_host_slot_and_owner_must_match(self):
        base=load_config(Path(__file__).resolve().parents[2]/"team_config.example.json")
        self.assertEqual(self.cfg["buddies"]["buddy2"]["character"],"wickerbottom")
        self.o["owner"]["guid"]=21
        self.assertIn("withdraw", restricted_actions_for("buddy1", for_roster(base,self.rows)))
        self.o["host_manager"]=False
        self.rows["buddy1"]["observation"].update(host_manager=True,owner=dict(guid=21))
        self.assertNotIn("withdraw", restricted_actions_for("buddy1", for_roster(base,self.rows)))

    def test_managed_trio_uses_shared_storage_without_a_fourth_actor(self):
        del self.rows["buddy3"]
        squad_base = load_config(Path(__file__).resolve().parents[2]/"team_config.example.json")
        cfg = for_roster(squad_base, self.rows)
        self.assertEqual(set(cfg["buddies"]), set(self.rows))
        self.assertEqual(cfg["buddies"]["buddy2"]["character"], "wickerbottom")
        for slot in ("buddy1", "buddy4"):
            limits = restricted_actions_for(slot, cfg)
            self.assertFalse({"withdraw", "deposit", "inspect_storage", "attack"} & limits)
            self.assertIn("give_owner", limits)
            self.assertIn("withdraw", restricted_actions_for(slot, squad_base))
        self.assertFalse(cfg.get("independent_squad"))
        self.assertFalse(cfg.get("shared_codex_planner"))
        self.assertNotIn("duo_wendy", cfg)
        for slot in ("buddy1", "buddy4"):
            squad_base["buddies"][slot]["restricted_actions"] = ["attack", "withdraw"]
            self.assertEqual(restricted_actions_for(slot, for_roster(squad_base, self.rows)), {"attack", "withdraw"})

    def test_hungry_guard_defers_blind_patrol_but_can_still_take_meat(self):
        from team_capabilities.planning.food_handoff import guard_meat_gap
        from team_capabilities.planning.buddy_routine import next_job
        del self.rows["buddy3"]
        row = self.rows["buddy4"]
        obs = row["observation"]
        obs.update(nearby=[], work_targets=[], capabilities=["search", "collect"], enemies=[])
        obs["buddy"].update(inventory={"torch": 1}, hunger=6, hunger_max=120)
        self.o["buddy"]["inventory"] = {"seeds": 8}
        donor = self.rows["buddy1"]["observation"]
        donor["buddy"]["inventory"] = {"froglegs": 3}
        self.assertEqual(guard_meat_gap(self.rows), {"buddy1": {"froglegs": 3}})
        self.assertEqual(next_job(row, "buddy4", (), 1)[1]["type"], "explore")
        row["_avoid_blind_search"] = True
        self.assertIsNone(next_job(row, "buddy4", (), 1))
        obs["nearby"] = [dict(guid=95, prefab="froglegs", product="froglegs", distance=1, can_take=True,
                              x=0, z=2)]
        self.assertEqual(next_job(row, "buddy4", (), 1)[1]["prefab"], "froglegs")
        obs["buddy"]["inventory"]["cookedmeat"] = 1
        self.assertFalse(guard_meat_gap(self.rows))
        del obs["buddy"]["inventory"]["cookedmeat"]
        donor["world"]["world_id"] = "other"
        self.assertFalse(guard_meat_gap(self.rows))

    def test_trio_requires_two_distinct_owned_peers_and_host(self):
        del self.rows["buddy3"]
        base = load_config(Path(__file__).resolve().parents[2]/"team_config.example.json")
        peer = self.rows["buddy4"]["observation"]
        for obj, key, value in ((peer["owner"], "guid", 88), (peer["buddy"], "guid", 21),
                                (peer["buddy"], "prefab", "winona"), (peer, "is_self", True),
                                (self.o, "host_manager", False)):
            old = obj[key]
            obj[key] = value
            self.assertIs(for_roster(base, self.rows), base)
            obj[key] = old

    def test_day_one_and_parallel_cooking(self):
        self.bag.update(farm_plow_item=1,seeds=1)
        self.f.update(has_field=False,fields=0,options=[dict(id="plow_6_2",x=6,z=2,action="farm_plow")])
        self.assertEqual(self.orders()["buddy2"]["plot_id"],"plow_6_2")
        self.assertFalse(self.cfg["shared_codex_planner"])
        self.assertNotIn("withdraw",self.limits["buddy1"])
        for i in (1,3,4):
            a=self.rows["buddy"+str(i)]["observation"]
            a["buddy"]["inventory"]=dict(berries=6, monstermeat=2)
            a["camp_work"]=dict(available=True,fixtures=[],meals=[
                dict(product="meatballs",ingredients=["berries"]*3+["monstermeat"])])
            for n in (93,94):
                bid=f"building:{n}"
                a["places"]["buildings"].append(dict(id=bid,status="observed",prefab="cookpot",x=2,z=n-93,arrived=True))
                a["camp_work"]["fixtures"].append(dict(building_id=bid,prefab="cookpot",phase="closed",items=[],contents_known=True))
        jobs=self.orders()
        self.assertEqual(jobs["buddy2"]["type"],"farm_plot")
        self.assertEqual(jobs["buddy1"]["type"],"cook_meal")
        pots=[v["building_id"] for v in jobs.values() if v["type"]=="cook_meal"]
        self.assertCountEqual(pots,["building:93","building:94"])
        # A second busy pot is not a hard limit when a third diner is ready.
        a=self.rows["buddy4"]["observation"]
        a["capabilities"].append("place")
        a["recipes"]["cookpot"]=dict(ready=True,placement=True,supported=True,product="cookpot")
        a["buddy"]["inventory"].update(twigs=20,charcoal=12,cutstone=6)
        self.assertEqual(self.orders()["buddy4"]["recipe_id"],"cookpot")

    def test_safely_plow_at_35_percent_hunger_without_meals(self):
        self.f.update(has_field=False,fields=0,options=[dict(id="plow_6_2",x=6,z=2,action="farm_plow")])
        for row in self.rows.values():
            row["observation"]["buddy"]["inventory"].clear()
        self.bag.update(farm_plow_item=1,seeds=6)
        b = self.o["buddy"]
        b.update(hunger=52.5,hunger_max=150)
        self.rows["buddy4"]["observation"]["buddy"]["hunger"]=12
        self.assertEqual(self.orders().get("buddy2",{}).get("plot_id"),"plow_6_2")
        b["hunger"]=52
        self.assertNotEqual(self.orders().get("buddy2",{}).get("plot_id"),"plow_6_2")
        b.update(hunger=75, freezing=True)
        self.assertNotEqual(self.orders().get("buddy2",{}).get("plot_id"),"plow_6_2")

    def test_farmer_collects_missing_flint_near_home(self):
        self.bag.clear()
        self.bag.update(seeds=6,log=12,cutgrass=9,flint=1)
        self.o["buddy"].update(hunger=75,hunger_max=150)
        self.f.update(has_field=False,fields=0,plowing=False)
        self.o["nearby"]=[dict(prefab="flint",product="flint",kind="pickup",guid=901,
                               x=3,z=1,distance=3,can_take=True)]
        self.assertEqual(self.orders().get("buddy2",{}).get("pickup_guid"),901)
        self.o["nearby"][0].update(x=43,distance=43)
        self.assertNotIn("pickup_guid", self.orders().get("buddy2",{}))

    def test_third_day_nearby_charcoal_before_long_food_search(self):
        o = self.rows["buddy3"]["observation"]
        o["equipment"]=[dict(prefab="torch",guid=50,usable=True,equipped=True,fuel_percent=1),
                        dict(prefab="axe",guid=51,usable=True,tools=["CHOP"])]
        o["capabilities"]+=["ignite_tree","work","collect","move","search"]
        b=o["buddy"]
        b.update(position=dict(x=75,z=0),in_light=True,health=150,health_max=150,
                 hunger=63,hunger_max=150,sanity=149,sanity_max=200,inventory=dict(axe=1,torch=1,log=5))
        o["foods"]=[]
        o["camp_work"]=dict(available=True,charcoal_scan_radius=8,trees=[
            dict(x=81,z=0,distance=6,status="ignitable",prefab="evergreen",guid=150)])
        def order():
            return self.orders().get("buddy3",{}).get("type")
        for phase,left in (("day",245),("dusk",80),("night",45)):
            for v in self.rows.values():
                v["observation"]["world"].update(day=3,phase=phase,seconds_until_next_phase=left)
            self.assertEqual(order(),"ignite_tree",phase)
            b.update(hunger=59)
            self.assertEqual(order(), "ignite_tree")  # nearby stop in any phase
            b.update(hunger=29)
            self.assertNotEqual(order(),"ignite_tree")
            b.update(hunger=63,sanity=40)
            self.assertNotEqual(order(),"ignite_tree")
            b.update(sanity=149)
            o["camp_work"]["trees"][0]["unsafe_reason"]="near_structure"
            self.assertNotEqual(order(),"ignite_tree")
            del o["camp_work"]["trees"][0]["unsafe_reason"]
        o["camp_work"]["trees"]=[]
        self.assertNotEqual(order(),"explore")

    def test_squad_first_night_charcoal_then_dawn_return(self):
        row = self.rows["buddy3"]
        o = row["observation"]
        o["equipment"]=[dict(prefab="torch",guid=50,usable=True,equipped=True,fuel_percent=1),
                        dict(prefab="axe",guid=51,usable=True,tools=["CHOP"])]
        o["capabilities"]+=["ignite_tree","work","collect","move","search"]
        o["buddy"].update(position=dict(x=75,z=0),in_light=True,health=120,health_max=150,
                          hunger=110,hunger_max=150,sanity=110,sanity_max=150)
        o["buddy"]["inventory"].update(axe=1,torch=1)
        o["camp_work"]=dict(available=True,charcoal_scan_radius=8,trees=[
            dict(x=81,z=0,distance=6,status="ignitable",prefab="evergreen",guid=150)])
        for v in self.rows.values():
            v["observation"]["world"].update(day=1,phase="night",seconds_until_next_phase=45)
        self.rows["buddy1"]["observation"]["buddy"]["inventory"]["charcoal"]=6
        self.assertNotEqual(self.orders().get("buddy3",{}).get("type"),"ignite_tree")
        self.rows["buddy1"]["observation"]["buddy"]["inventory"]["charcoal"]=0
        self.cfg["controlled_charcoal"]=False
        self.assertNotEqual(self.orders().get("buddy3",{}).get("type"),"ignite_tree")
        self.cfg["controlled_charcoal"]=True
        squad.sync_household(self.rows)
        c=CampDispatch()
        c.plan(self.rows,100,self.limits,cfg=self.cfg)
        task=c.board("buddy3",row)["tasks"][0]
        self.assertEqual(task["target"],dict(type="ignite_tree",tree_guid=150))
        o["equipment"][0]["fuel_percent"]=.15
        self.assertIsNone(c.board("buddy3",row))
        o["equipment"][0]["fuel_percent"]=1
        c.accepted("buddy3",row,task,100)
        o["camp_work"]["trees"][0]["status"]="burning"
        c.plan(self.rows,101,self.limits,cfg=self.cfg)
        for v in self.rows.values():
            v["observation"]["world"].update(day=2,phase="day",seconds_until_next_phase=245)
        o["camp_work"]["trees"]=[]
        o["buddy"]["position"]["x"]=125
        squad.sync_household(self.rows)
        c.plan(self.rows,220,self.limits,cfg=self.cfg)
        self.assertEqual(c.board("buddy3",row)["tasks"][0]["target"],dict(type="move_to",x=75,z=0,arrival_radius=3))

    def test_hungry_guard_cooks_first_meatball_without_double_booking(self):
        for slot in ("buddy1","buddy4"):
            o=self.rows[slot]["observation"]
            o["buddy"].update(inventory=dict(meat=1,berries=3))
            o["camp_work"]=dict(available=True,fixtures=[
                dict(building_id="building:93",prefab="cookpot",phase="closed",items=[],contents_known=True)],
                meals=[dict(product="meatballs",ingredients=["berries"]*3+["meat"])])
            o["places"]["buildings"].append(dict(id="building:93",status="observed",prefab="cookpot",x=2,z=1,arrived=True))
        o["buddy"].update(hunger=60,hunger_max=120)
        orders=self.orders()
        self.assertEqual(orders["buddy4"].get("product"),"meatballs")
        self.assertEqual(sum(t.get("building_id")=="building:93" for t in orders.values()),1)
        o["buddy"]["inventory"]["berries"]=2
        self.assertNotEqual(self.orders().get("buddy4",{}).get("type"),"cook_meal")

    def test_paired_sowing_stops_at_eight(self):
        self.bag.update(tomato_seeds=4,potato_seeds=4,seeds=4)
        counts=dict(tomato=0,potato=0)
        self.f["options"]=[dict(id="sow_1_"+k,seed=k,action="farm_sow")
                           for k in ("tomato_seeds","potato_seeds","seeds")]
        for n in range(9):
            self.f.update(tile=dict(plants=n,counts=counts), plants=n,empty_mounds=1)
            plan=field_plan(self.o,{})
            if n==8:
                self.assertNotIn("下一步",plan)
                break
            seed=plan["优先播种"]
            self.assertNotEqual(seed,"seeds")
            self.bag[seed]-=1
            counts[seed.split("_")[0]]+=1
        self.assertEqual(counts,dict(tomato=4,potato=4))

    def test_trial_and_seasons(self):
        self.bag.update(seeds=1)
        self.f["options"]=[dict(id="sow_3_"+k,seed=k,action="farm_sow")
                           for k in ("tomato_seeds","potato_seeds","seeds")]
        self.assertEqual(self.orders()["buddy2"]["plot_id"],"sow_3_seeds")
        self.bag.update(tomato_seeds=4,potato_seeds=4)
        for season,crop in (("winter","potato"),("summer","tomato")):
            self.o["world"]["season"]=season
            self.assertEqual(field_plan(self.o,{})["优先播种"],crop+"_seeds")

    def test_bird_and_book(self):
        self.f.update(cage="occupied",plants=3,trial_only=False,tile=dict(plants=3,demand=[0,0,4],nutrients=[4,4,0]))
        self.bag.update(tomato=2,seeds=9,book_horticulture=1)
        self.f["options"]=[dict(action="farm_bird"+p,id="bird"+p+"_17") for p in ("tomato","seeds")]
        self.assertEqual(self.orders()["buddy2"]["plot_id"],"birdtomato_17")
        self.bag.pop("tomato")
        self.assertEqual(self.orders()["buddy2"]["plot_id"],"birdseeds_17")
        self.bag["seeds"]=8
        self.assertNotIn("plot_id",self.orders().get("buddy2",{}))
        self.f["trial_only"]=True
        self.assertEqual(self.orders()["buddy2"]["prefab"],"book_horticulture")
        self.o["buddy"]["sanity"]=60
        self.assertNotEqual(self.orders().get("buddy2",{}).get("prefab"),"book_horticulture")
        validate_target(dict(type="farm_plot",plot_id="birdasparagus_17"))
        with self.assertRaises(ValueError):
            validate_target(dict(type="farm_plot",plot_id="birdunknown_17"))

    def test_dry_plot_collects_nearby_can_material_but_no_duplicate(self):
        self.f.update(dry=True, plants=2)
        self.o["recipes"]["wateringcan"]=dict(known=True,product="wateringcan",supported=True,
            ingredients=[dict(prefab="boards",count=2),dict(prefab="rope",count=1)])
        self.o["nearby"]=[dict(prefab="log",product="log",kind="pickup",guid=901,
                               x=3,z=1,distance=3,can_take=True)]
        from team_capabilities.food.buddy_agriculture import _field
        self.assertEqual(self.orders()["buddy2"]["prefab"], "log")
        self.assertEqual(_field(self.rows["buddy2"], False, [])["pickup_guid"],901)
        self.bag.update(wateringcan=1)
        self.assertIsNone(_field(self.rows["buddy2"], False, []))

    def test_tools_first_and_book_materials(self):
        self.f.update(fields=0,has_field=False)
        self.bag.update(seeds=1,boards=3,rope=2,flint=6)
        def rec(product,**items):
            self.o["recipes"][product]=dict(ready=True,product=product,supported=True,
                ingredients=[dict(prefab=k,count=n) for k,n in items.items()])
        rec("farm_plow_item",boards=3,rope=2,flint=2)
        self.assertEqual(self.orders()["buddy2"]["recipe_id"],"farm_plow_item")
        self.f.update(fields=1,has_field=True,plants=2,trial_only=True)
        rec("book_horticulture",papyrus=2,poop=5,seeds=5)
        self.bag.update(seeds=5,papyrus=2,poop=5)
        self.assertNotEqual(self.orders().get("buddy2",{}).get("recipe_id"),"book_horticulture")
        self.bag["seeds"]=6
        self.assertEqual(self.orders()["buddy2"]["recipe_id"],"book_horticulture")

    def test_actionable_nutrients(self):
        self.f.update(tile=dict(plants=4,nutrients=[0,30,4],demand=[8,8,16]),plants=4)
        self.f["options"]=[dict(action="farm_feed",id="feed_4_spoiled_fish_small")]
        self.bag["spoiled_fish_small"]=1
        self.assertEqual(self.orders()["buddy2"]["plot_id"],"feed_4_spoiled_fish_small")
        self.assertEqual(set(field_plan(self.o,{})["补肥来源"]),{"催长","粪肥"})

    def test_meter(self):
        usage=dict(input_tokens=743,output_tokens=20,input_tokens_details=dict(text_tokens=743),
                   output_tokens_details=dict(text_tokens=3,audio_tokens=17))
        self.assertEqual(usage_cost(usage),1332000)
        now=10
        meter=SpeechMeter(clock=lambda:now)
        meter.tick("w")
        meter.record("buddy2","w",usage)
        meter.record("buddy1","w",None)
        now+=3600
        with self.assertLogs("buddy.game_voice") as logs:
            meter.tick("w")
        self.assertIn("requests=2 missing_usage=1 estimate_cny=0.0013320",logs.output[0])
        self.assertEqual(meter.count,0)

    def test_fish_clock(self):
        world=dict(world_id="farm",season="autumn",day=2,time=.25,phase="day")
        obs=dict(world=world,buddy=dict(position=dict(x=0,z=0)),buddy_id="buddy1",version=1,
                 perception=dict(cell_size=4,cells=[dict(gx=i,gz=0,land=True) for i in range(10)],
                 pois=[dict(prefab="pond",x=16,z=0,fish_left=0,fish_seconds=96),
                       dict(prefab="pond",x=24,z=0,fish_left=2,fish_seconds=80)]))
        with tempfile.TemporaryDirectory() as root:
            graph=WorldGraph(persist_root=Path(root))
            graph.observe(obs)
            graph.save(force=True)
            obs["perception"]["pois"]=[]
            graph=WorldGraph(persist_root=Path(root))
            graph.observe(obs)
            hints=pond_sites(graph,obs,1)
            self.assertEqual([p["fish_left"] for p in hints],[0,2])
            self.assertEqual([p["x"] for p,_ in _sites(dict(observation=obs,pond_sites=hints))],[24])
            world["time"]=.46
            self.assertNotIn("fish_left",pond_sites(graph,obs)[0])
            world["time"]=.10
            graph.observe(obs)
            self.assertNotIn("fish_left",pond_sites(graph,obs)[0])
