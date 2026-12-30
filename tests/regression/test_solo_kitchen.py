"""Solo Wendy after science. Drive the real scheduler and native task executor."""
import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from executor.board_contract import validate_plan
from executor.companion_tasks import CompanionTasks
from team_capabilities.camp.buddy_camp_dispatch import CampDispatch
from team_capabilities.execution.buddy_forage import Forager, plan_camp_and_pond
from team_capabilities.expedition.buddy_gather import GatherQueue
from team_capabilities.runtime.buddy_config import DEFAULT_CONFIG, for_roster, restricted_actions_for
from . import test_solo_quarry
from .test_production_rules import recipe


class SoloKitchen(unittest.TestCase):
    def test_wendy_drop_stack_rpc(self):
        try:
            from lupa.lua51 import LuaRuntime
        except ImportError:
            self.skipTest("requires Lua 5.1")
        LuaRuntime(unpack_returned_tuples=True).execute("dofile('tests/regression/drop_stack_rpc.lua')")

    def setUp(self):
        f = self.f = test_solo_quarry.SoloQuarry()
        f.setUp()
        self.cfg = for_roster(DEFAULT_CONFIG, f.rows)
        self.o, self.b, self.bag = o, b, bag = f.o, f.b, f.bag
        self.client = f.client
        self.client.camp = self.camp = CampDispatch()
        self.client.ponds = SimpleNamespace(water=SimpleNamespace(active=False), orders=Mock(return_value={}))
        o.update(buddy_id="buddy1", structures=[])
        o["world"]["day"] = 6
        o["equipment"][0]["guid"] = 7
        o["capabilities"] += ["ignite_tree","visit_building","cook_meal"]
        o["places"]["buildings"] = [
            dict(id="building:10",prefab="researchlab",status="observed",x=0,z=1,arrived=True),
            dict(id="building:11",prefab="firepit",status="observed",x=1,z=2)]
        o.setdefault("recipes",{}).update(
            cookpot=recipe("cookpot",dict(cutstone=3,charcoal=6,twigs=6),
                           placement=True,reason="ingredients_missing"),
            cutstone=recipe("cutstone",dict(rocks=3),ready=True),
            axe=recipe("axe",dict(flint=1,twigs=1),ready=True),
            pickaxe=recipe("pickaxe",dict(flint=2,twigs=2),ready=True))
        bag.update(twigs=20,flint=6,cutgrass=33,log=15)

    def plan(self,blocked=(),busy=(),now=100):
        limits = set(blocked) | restricted_actions_for("buddy1",self.cfg)
        self.client.offers = self.f.orders(limits,busy)
        plan_camp_and_pond(self.client,self.f.rows,now,{"buddy1":limits},set(busy),cfg=self.cfg)
        if "buddy1" in self.camp.orders:
            self.board = self.camp.board("buddy1",self.f.row)
            return self.board["tasks"][0]["target"]

    def action(self):
        c = CompanionTasks()
        c.adopt(validate_plan(self.board,self.f.row),self.o)
        return c.next_action(self.o)[1:]

    def tree(self):
        self.bag.update(rocks=9,axe=1)
        self.o["equipment"].append(dict(prefab="axe",guid=5,usable=True,tools=["CHOP"]))
        self.o["camp_work"] = dict(available=True,charcoal_scan_radius=8,trees=[
            dict(x=81,z=0,distance=6,status="ignitable",prefab="evergreen",guid=150)])

    def test_reissued_log_order_after_failed_loose_stack(self):
        c=CompanionTasks()
        self.bag.pop("log",None)
        plan=dict(goal="取木材",tasks=[dict(id="wood",priority=1,title="取木材",
                  target=dict(type="inventory",prefab="log",count=2))])
        clean=validate_plan(plan,self.f.row)
        c.adopt(clean,self.o)
        r=c.goals.records["wood"]
        r["missing_logs"]=[81]
        c.refresh_log_orders(clean)
        self.assertEqual(r["missing_logs"],[81])
        c.defer_task("wood","recovery_item_unavailable")
        c.refresh_log_orders(dict(tasks=[]))
        exact=dict(clean["tasks"][0],target=dict(clean["tasks"][0]["target"],pickup_guid=81))
        c.refresh_log_orders(dict(tasks=[exact]))
        self.assertEqual(r["missing_logs"],[81])
        c.adopt(clean,self.o)
        self.assertNotIn("missing_logs",c.goals.records["wood"])
        self.assertFalse(c.goals.records["wood"]["blocked"])

    def test_refuel_unblocks_meal_and_same_tick_dispatch_has_receipt_key(self):
        self.o["capabilities"] += ["eat","refuel"]
        self.bag.update(meat=1)
        self.o["foods"]=[dict(prefab="meat",count=1,hunger_delta=25,health_delta=1,sanity_delta=-10)]
        plan=dict(goal="烤肉",tasks=[
            dict(id="meal",priority=1,title="吃饭",depends_on=["wood"],
                 target=dict(type="eat",prefab="meat",count=1)),
            dict(id="wood",priority=1,title="添柴",
                 target=dict(type="refuel",building_id="building:11",fuel_prefab="log",count=1))])
        c=CompanionTasks()
        c.adopt(validate_plan(plan,self.f.row),self.o)
        c.defer_task("meal","action_failed:need_lit_fire")
        c.on_result("wood",dict(status="failed",reason="need_lit_fire"),self.o)
        self.assertTrue(c.goals.records["meal"]["blocked"])
        c.on_result("wood",dict(status="completed",reason="fuel_added",data=dict(count=1)),self.o)
        self.assertFalse(c.goals.records["meal"]["blocked"])
        ready=dict(plan["tasks"][0],status="ready")
        c.view=Mock(return_value=dict(status="active",tasks=[ready],execution_task_ids=["meal"]))
        c.goals.records["meal"].pop("transfer_key",None)
        task,op,args=c.next_action(self.o)
        self.assertEqual(op,"eat")
        self.assertTrue(args["task_key"])
        self.assertEqual(args,c.next_action(self.o)[2])

    def test_monster_meat_order_uses_nearby_fire_but_does_not_displace_safe_food(self):
        self.o["capabilities"] += ["eat","hunger"]
        self.b.update(hunger=5)
        self.bag.update(monstermeat=2,meatballs=1)
        self.o["foods"]=[dict(prefab="monstermeat",count=2,hunger_delta=18.75,health_delta=-15,sanity_delta=-15),
                         dict(prefab="meatballs",count=1,hunger_delta=62.5,health_delta=3,sanity_delta=5)]
        def action(target):
            c=CompanionTasks()
            plan=dict(goal="补餐",tasks=[dict(id="meal",priority=1,title="吃饭",target=target)])
            c.adopt(validate_plan(plan,self.f.row),self.o)
            _,op,args=c.next_action(self.o)
            self.assertEqual(op,"eat")
            return args
        ratio=dict(type="hunger_ratio",at_least=.75)
        self.assertEqual(action(ratio)["prefab"],"meatballs")
        self.o["foods"].pop()
        del self.bag["meatballs"]
        self.o["refueling"]=dict(targets=[dict(prefab="campfire",lit=True,distance=2.82)])
        for target in (ratio, dict(type="eat",prefab="monstermeat",count=2)):
            args=action(target)
            self.assertEqual((args["prefab"],args["total_count"],args.get("roast_nearby")),("monstermeat",1,True))

    def test_cooked_monster_meat_uses_one_raw_portion_or_existing_meal(self):
        self.o["capabilities"].append("eat")
        for item in ("monstermeat", "cookedmonstermeat"):
            self.bag.clear()
            self.bag[item] = 2
            self.o["foods"] = [dict(prefab=item,count=2,hunger_delta=18.75,health_delta=-3,sanity_delta=-10)]
            c = CompanionTasks()
            plan = dict(goal="烤熟吃", tasks=[dict(id="food",priority=1,title="熟肉",
                        target=dict(type="eat",prefab="cookedmonstermeat",count=2))])
            c.adopt(validate_plan(plan,self.f.row),self.o)
            _,op,args = c.next_action(self.o)
            self.assertEqual((op,args["prefab"]),("eat",item))
            self.assertEqual(bool(args.get("roast_nearby")),item == "monstermeat")
            self.assertEqual(args["total_count"],1 if item == "monstermeat" else 2)

    def test_shoreline_pickup_is_only_for_unclaimed_drops_at_feet(self):
        self.b.update(position=dict(x=308.15,z=21.34))
        for extra in ({},dict(distance=6),dict(owner_guid=2),dict(x=317),dict(can_take=False)):
            row = dict(guid=116910,kind="pickup",x=310.2,z=20.4,distance=2.26,
                       prefab="meat",product="meat",can_take=True)
            row.update(extra)
            self.o["nearby"] = [row]
            c = CompanionTasks()
            plan = dict(goal="收肉",tasks=[dict(id="loot",priority=1,title="收肉",
                        target=dict(type="inventory",prefab="meat",count=1,allow_search=False,pickup_guid=116910))])
            c.adopt(validate_plan(plan,self.f.row),self.o)
            c.search.shore_check = Mock(return_value="blocked_destination")
            _,op,args = c.next_action(self.o)
            self.assertEqual(op=="collect",not extra, (op,args,extra))

    def test_explicit_manure_refuel(self):
        self.o["capabilities"].append("refuel")
        self.o["places"]["buildings"][1]["arrived"] = True
        for fuel in ("poop","guano"):
            self.bag[fuel] = 2
            c = CompanionTasks()
            plan = dict(goal="续火",tasks=[dict(id="fuel",priority=1,title="续火",
                        target=dict(type="refuel",building_id="building:11",fuel_prefab=fuel,count=2))])
            c.adopt(validate_plan(plan,self.f.row),self.o)
            _,op,args = c.next_action(self.o)
            self.assertEqual((op,args.get("fuel_prefab")),("refuel",fuel))

    def test_leafy_meat_can_use_nearby_fire_without_requiring_one(self):
        self.o["capabilities"] += ["eat","hunger"]
        self.b.update(hunger=5)
        self.bag.update(plantmeat=2)
        self.o["foods"]=[dict(prefab="plantmeat",count=2,hunger_delta=12.5,health_delta=0,sanity_delta=-10)]
        for target in (dict(type="eat",prefab="plantmeat",count=1),dict(type="hunger_ratio",at_least=.75)):
            c=CompanionTasks()
            plan=dict(goal="补餐",tasks=[dict(id="meal",priority=1,title="吃饭",target=target)])
            c.adopt(validate_plan(plan,self.f.row),self.o)
            _,op,args=c.next_action(self.o)
            self.assertEqual((op,args["prefab"],args["total_count"],args.get("roast_nearby")),("eat","plantmeat",1,True))

    def test_optional_roast_batch_keeps_counting_mode_when_a_fire_changes(self):
        self.o["capabilities"].append("eat")
        self.bag["plantmeat"]=2
        self.o["foods"]=[dict(prefab="plantmeat",count=2,hunger_delta=12.5,health_delta=0,sanity_delta=-10)]
        plan=dict(goal="补餐",tasks=[dict(id="meal",priority=1,title="吃饭",
                  target=dict(type="eat",prefab="plantmeat",count=2))])
        for lit in (False,True):
            fire=dict(prefab="firepit",lit=lit,distance=3)
            self.o["refueling"]=dict(targets=[fire])
            self.o["transfer_receipts"]=[]
            c=CompanionTasks()
            c.adopt(validate_plan(plan,self.f.row),self.o)
            task,op,args=c.next_action(self.o)
            self.assertEqual(args["total_count"],1 if lit else 2)
            c.note_action(task,op,args)
            receipt=dict(task_key=args["task_key"],count=1)
            c.on_result(task["id"],dict(status="completed",reason="food_eaten",data=receipt),self.o)
            self.o["transfer_receipts"]=[receipt]
            fire["lit"]=not lit
            _,_,second=c.next_action(self.o)
            self.assertEqual(second["total_count"],args["total_count"])
            self.assertEqual(second["task_key"]!=args["task_key"],lit)
            self.o["transfer_receipts"].append(dict(task_key=second["task_key"],count=second["total_count"]))
            self.assertEqual(c.view(self.o)["tasks"][0]["status"],"done")

    def test_birchnut_uses_cooked_diet_and_one_serving(self):
        self.o["capabilities"] += ["eat"]
        self.bag.update(acorn=2)
        self.o["foods"]=[]
        plan=dict(goal="烤桦栗果",tasks=[dict(id="nuts",priority=1,title="吃饭",
                  target=dict(type="eat",prefab="acorn",count=2))])
        for can_roast in (False,True):
            self.o["can_roast_acorn"]=can_roast
            c=CompanionTasks()
            c.adopt(validate_plan(plan,self.f.row),self.o)
            _,op,args=c.next_action(self.o)
            if can_roast:
                self.assertEqual((op,args["prefab"],args["total_count"],args["roast_nearby"]),("eat","acorn",1,True))
            else:
                self.assertNotEqual(op,"eat")

    def test_two_roasts_preserve_progress_across_duplicate_receipts(self):
        self.o["capabilities"] += ["eat"]
        self.bag.update(meat=2)
        self.o["foods"]=[dict(prefab="meat",count=2,hunger_delta=25,health_delta=1,sanity_delta=-10)]
        plan=dict(goal="烤肉",tasks=[dict(id="meal",priority=1,title="吃饭",
                  target=dict(type="eat",prefab="meat",count=2))])
        c=CompanionTasks()
        c.adopt(validate_plan(plan,self.f.row),self.o)
        task,op,args=c.next_action(self.o)
        self.assertEqual((op,args["total_count"],args["roast_nearby"]),("eat",1,True))
        self.assertEqual(args,c.next_action(self.o)[2])
        c.note_action(task,op,args)
        first=dict(task_key=args["task_key"],count=1)
        c.on_result(task["id"],dict(status="completed",reason="food_eaten",data=first),self.o)
        self.o["transfer_receipts"]=[first,first]
        _,op,second=c.next_action(self.o)
        self.assertNotEqual(args["task_key"],second["task_key"])
        self.assertEqual(c.view(self.o)["tasks"][0]["progress"]["current"],1)
        self.o["transfer_receipts"].append(dict(task_key=second["task_key"],count=1))
        self.assertEqual(c.view(self.o)["tasks"][0]["status"],"done")

    def test_ratio_meals_roast_raw_meat_one_receipt_per_serving(self):
        self.o["capabilities"] += ["eat","hunger","heal"]
        self.o["foods"] = [dict(prefab="froglegs", hunger_delta=12.5, health_delta=1, sanity_delta=-10)]
        self.b.update(hunger=55,health=50)
        self.bag.update(froglegs=2)
        for metric in ("hunger_ratio","health_ratio"):
            c=CompanionTasks()
            plan=dict(goal="自主生存",tasks=[dict(id="dusk11_meal",priority=1,title="吃饭",
                       target=dict(type=metric,at_least=.75))])
            c.adopt(validate_plan(plan,self.f.row),self.o)
            task,op,args=c.next_action(self.o)
            self.assertEqual((op,args["prefab"],args["roast_nearby"],args["total_count"]),("eat","froglegs",True,1))
            self.assertEqual(c.next_action(self.o)[2],args)
            c.note_action(task,op,args)
            c.on_result(task["id"],dict(status="completed",reason="food_eaten",
                        data=dict(task_key=args["task_key"],count=1)),self.o)
            self.assertNotEqual(c.next_action(self.o)[2]["task_key"],args["task_key"])

    def test_survival_progress_replays_mixed_receipts_without_a_live_action(self):
        receipts = [dict(task_key=k, count=n) for k,n in (
            ("peer", 12), ("roast", 1), ("base", 2), ("base_h_salve", 1),
            ("base_e_froglegs", 3), ("base_f_log", 2), ("base", 1))]
        state = {"_companion": {"transfer_receipts": receipts}}
        for metric,expected in (
                ("hunger_ratio", {"hunger_eaten": 2}),
                ("health_ratio", {"heal_counts":{"salve":1}, "eat_counts":{"froglegs":3}}),
                ("thermal_comfort", {"thermal_fuel_counts":{"log":2}})):
            with self.subTest(metric=metric):
                record = dict(transfer_key="base", roast_keys={"froglegs":"roast","meat":"later"})
                for _ in range(2):
                    CompanionTasks.progress({"target":{"type":metric}}, record, state)
                self.assertEqual(record, dict(transfer_key="base", roast_keys={"meat":"later"}, **expected))

    def test_duo_local_meals_reserve_each_pot_and_expand_on_backlog(self):
        from copy import deepcopy
        from team_capabilities.runtime.buddy_config import restricted_actions_for
        self.b["position"]=dict(x=0,z=0)
        self.bag.update(berries=6,monstermeat=2)
        self.o["camp_work"]=dict(available=True,fixtures=[],
            meals=[dict(product="meatballs",ingredients=["berries"]*3+["monstermeat"])])
        def add_pot(o,n):
            bid=f"building:{n}"
            o["places"]["buildings"].append(dict(id=bid,status="observed",prefab="cookpot",x=2,z=n-93,arrived=True))
            o["camp_work"]["fixtures"].append(dict(building_id=bid,prefab="cookpot",phase="closed",items=[],contents_known=True))
        add_pot(self.o,93)
        peer=deepcopy(self.f.row)
        p=peer["observation"]
        p.update(buddy_id="buddy2",host_manager=False)
        p["buddy"].update(prefab="wilson",guid=999)
        self.f.rows["buddy2"]=peer
        self.cfg=for_roster(DEFAULT_CONFIG,self.f.rows)
        self.assertFalse({"deposit","withdraw","attack"} & restricted_actions_for("buddy1",self.cfg))
        self.plan()
        self.assertEqual(self.camp.orders["buddy2"][1]["building_id"],"building:93")
        self.assertNotEqual(self.camp.orders.get("buddy1",(None,{}))[1].get("type"),"cook_meal")
        self.o["recipes"]["cookpot"].update(ready=True,reason="")
        self.bag.update(charcoal=6,cutstone=3)
        self.assertNotEqual((self.plan() or {}).get("prefab"),"cookpot")
        self.bag.update(charcoal=10,cutstone=5)
        self.o["structures"]=[dict(prefab="cookpot",x=2,z=0)]
        expansion=self.plan()
        self.assertEqual(expansion["prefab"],"cookpot")
        self.assertGreater((expansion["x"]-2)**2+expansion["z"]**2,expansion["radius"]**2)
        self.assertEqual(self.action()[0],"place")
        add_pot(self.o,94)
        add_pot(p,94)
        self.assertEqual(self.plan()["building_id"],"building:94")
        self.assertEqual(self.camp.orders["buddy2"][1]["building_id"],"building:93")
        self.assertEqual(self.action()[0],"cook_load")
        self.bag.update(monstermeat=0)
        self.assertNotEqual((self.plan() or {}).get("type"),"cook_meal")

    def test_duo_retains_host_charcoal_and_first_pot(self):
        from copy import deepcopy
        peer = deepcopy(self.f.row)
        p = peer["observation"]
        p.update(buddy_id="buddy2",host_manager=False)
        p["buddy"].update(prefab="wilson",guid=999,position=dict(x=0,z=0),
                          inventory=dict(twigs=40,cutgrass=34,torch=1))
        self.f.rows["buddy2"] = peer
        self.cfg = for_roster(DEFAULT_CONFIG,self.f.rows)
        self.tree()
        self.bag.update(twigs=2,cutstone=3,charcoal=1)
        self.assertEqual(self.plan()["type"],"ignite_tree")
        self.assertEqual(self.action(),("ignite_tree",dict(tree_guid=150)))
        self.b.update(position=dict(x=0,z=0))
        p["capabilities"] += ["give_buddy"]
        p["buddy"].update(position=dict(x=1,z=1))
        self.assertIsNone(self.plan(now=110))
        self.assertEqual(self.camp.board("buddy2",peer)["tasks"][0]["target"],
                         dict(type="give_buddy",target_buddy_id="buddy1",prefab="twigs",count=6))
        self.bag.update(charcoal=6,twigs=8)
        self.o["recipes"]["cookpot"]["ready"]=True
        self.assertEqual(self.plan(now=150)["recipe_id"],"cookpot")
        self.assertEqual(self.action()[0],"place")
        peer["current_task_board"]=dict(tasks=[dict(id="peer_pot",status="ready",
            target=dict(type="structure",prefab="cookpot"))])
        self.assertIsNone(self.plan(now=160))

    def test_tool_break_with_twelve_stacks_then_stone_while_model_pending(self):
        self.bag.update(axe=1,nitre=4,monstermeat=1,trap=1,goldnugget=1,abigail_flower=1,shovel=1)
        self.assertEqual(len(self.bag),12)
        self.assertEqual(self.plan()["recipe_id"],"pickaxe")
        self.assertEqual(self.action(),("craft",{"recipe_id":"pickaxe"}))
        self.f.pick()
        self.f.row["_strategy"] = dict(job="mine",needs={"goldnugget":20})
        step = self.plan()
        self.assertEqual(step["prefab"],"rocks")
        self.assertFalse(step["allow_search"])
        self.assertEqual(self.action()[0],"equip")
        self.assertTrue(asyncio.run(Forager("buddy1").step(
            self.client,{"members":self.f.rows},manager=True)))
        self.assertIsNotNone(self.f.trip.anchor)
        self.assertNotIn("buddy1",self.client.versions)

    def test_known_rock_before_frontier_and_no_stack_detour(self):
        self.f.pick()
        self.assertIsNone(self.plan(busy=["buddy1"]))
        self.o["work_targets"] = []
        self.b["position"]["x"] = 0
        self.assertEqual(self.plan()["type"],"move_to")
        self.o["nearby"] = [dict(guid=8,kind="pick",prefab="grass",product="cutgrass",distance=1,x=1,z=0)]
        self.assertIsNone(GatherQueue().offer(self.f.row,"buddy1",set(),100))

    def test_fire_receipt_serves_one_at_a_time_even_if_the_scan_misses_it(self):
        from executor.team_runner import field_meal
        self.o["capabilities"].append("eat")
        self.b.update(free_slots=1,items=[{}]*12)
        self.bag["froglegs"]=4
        self.o["foods"]=[dict(prefab="froglegs",count=4,hunger_delta=12.5,health_delta=0,sanity_delta=-10)]
        tasks=[dict(status="done",target=dict(type="structure",prefab="campfire")),
               dict(status="blocked",target=dict(type="eat",prefab="froglegs"))]
        def meal(now=109):
            return field_meal(self.o,tasks,now,100,0)
        for hunger in (63.5,70.8,83):
            self.b["hunger"]=hunger
            op,args=meal()
            self.assertEqual((op,args["prefab"],args["total_count"],args["roast_nearby"]),
                             ("eat","froglegs",1,True))
        self.b["hunger"]=90
        self.assertIsNone(meal())
        self.b["hunger"]=70
        self.assertIsNone(meal(116))
        self.o["refueling"]=dict(targets=[dict(prefab="firepit",lit=True,distance=2)])
        self.assertEqual(meal(116)[0],"eat")
        self.b["free_slots"]=0
        self.assertIsNone(meal())
        self.b["free_slots"]=1
        self.o["escape"]=True
        self.assertIsNone(meal())
        self.o["escape"]=False
        tasks.append(dict(status="ready",target=dict(type="cook_load",prefab="froglegs")))
        self.assertIsNone(meal())

    def test_after_snack_take_short_known_route_before_search(self):
        self.f.pick()
        self.b["position"]["x"]=35
        for rock in self.o["work_targets"]:
            rock["x"]-=40
        self.assertEqual(self.plan()["prefab"],"rocks")
        self.o["work_targets"]=[]
        self.b["position"]["x"]=0
        self.b.update(hunger=71)
        self.assertIsNone(self.plan())
        self.b.update(hunger=82)
        self.assertEqual(self.plan()["type"],"move_to")
        self.b["position"]["x"]=-40
        self.assertNotEqual((self.plan() or {}).get("type"),"move_to")

    def test_foraging_does_not_interrupt_mining_after_recovery(self):
        self.f.pick()
        self.plan()
        self.board["tasks"][0]["status"]="ready"
        self.f.row["current_task_board"]=self.board
        self.o["nearby"]=[dict(prefab="carrot_planted",kind="pick",product="carrot",
                               guid=930,x=76,z=0,distance=1,can_take=True)]
        actor=Forager("buddy1")
        self.b.update(hunger=65)
        self.assertEqual(actor.patch(self.f.row,200,manager=True)["tasks"][0]["target"]["prefab"],"carrot")
        self.b.update(hunger=82)
        self.assertIsNone(actor.patch(self.f.row,220,manager=True))
        self.assertFalse(actor.hungry)
        self.b.update(hunger=60)
        self.assertTrue(actor.patch(self.f.row,240,manager=True))

    def torch_trip(self, day=1):
        self.tree()
        self.o["places"]["buildings"] = []
        self.o["world"].update(day=day, phase="night", seconds_until_next_phase=45)
        self.o["equipment"][0].update(usable=True, equipped=True, fuel_percent=1)
        self.b.update(health=120, health_max=150, hunger=110, hunger_max=150, sanity=110, sanity_max=150)

    def test_torch_trip_before_lab_and_next_day_return(self):
        self.torch_trip()
        self.assertEqual(self.plan(), dict(type="ignite_tree", tree_guid=150))
        self.assertEqual(self.action(), ("ignite_tree", {"tree_guid":150}))
        self.camp.accepted("buddy1", self.f.row, self.board["tasks"][0], 100)
        self.o["camp_work"]["trees"][0]["status"] = "burning"
        self.assertIsNone(self.plan(busy={"buddy1"}, now=101))
        self.b["position"]["x"] = 125
        self.o["camp_work"]["trees"] = []
        self.o["world"].update(day=2, phase="day", seconds_until_next_phase=235)
        self.assertEqual(self.plan(now=260), dict(type="move_to", x=75, z=0, arrival_radius=3))
        self.b["position"]["x"] = 75
        self.o["camp_work"]["trees"] = [dict(guid=150,status="burnt",x=81,z=0,distance=6,prefab="evergreen")]
        self.o["work_targets"] = [dict(guid=150,work="CHOP",prefab="evergreen",products=["charcoal"],distance=6)]
        self.assertEqual(self.plan(now=271)["source_prefabs"], ["evergreen"])
        self.o["camp_work"]["trees"] = []
        self.o["work_targets"] = []
        self.bag["charcoal"] = 1
        self.plan(now=280)
        self.assertFalse(self.camp.projects.shift.overnight)

    def test_even_late_autumn_torch_trip_without_axe(self):
        self.torch_trip(13)
        self.bag.pop("axe")
        self.o["equipment"].pop()
        self.assertEqual(self.plan()["tree_guid"], 150)
        self.camp.accepted("buddy1", self.f.row, self.board["tasks"][0], 100)
        self.o["camp_work"]["trees"][0]["status"] = "burnt"
        self.o["world"].update(day=14, phase="day", seconds_until_next_phase=235)
        self.assertEqual(self.plan(now=200)["recipe_id"], "axe")

    def test_torch_trip_rechecks_and_respects_limits(self):
        self.torch_trip(6)
        torch = self.o["equipment"][0]
        self.assertEqual(self.plan()["tree_guid"], 150)
        torch.update(fuel_percent=.4)
        self.assertIsNone(self.camp.board("buddy1", self.f.row))
        self.assertIsNone(self.plan())
        torch.update(fuel_percent=1, equipped=False)
        self.assertIsNone(self.plan())
        torch.update(equipped=True)
        self.o["world"]["israining"] = True
        self.assertIsNone(self.plan())
        self.o["world"]["israining"] = False
        self.o["camp_work"]["trees"][0]["status"] = "unsafe"
        self.assertIsNone(self.plan())
        self.o["camp_work"]["trees"][0]["status"] = "ignitable"
        self.assertIsNone(self.plan(["ignite_tree"]))
        self.cfg["controlled_charcoal"] = False
        self.assertIsNone(self.plan())
        self.cfg["controlled_charcoal"] = True
        self.bag["charcoal"] = 6
        self.assertIsNone(self.plan())
        del self.bag["charcoal"]
        self.o["places"]["buildings"].append(dict(id="building:12",prefab="cookpot",status="observed",x=1,z=2))
        self.assertIsNone(self.plan())

    def test_autumn_woodland_one_light_then_harvest_spread(self):
        self.torch_trip(7)
        trees = self.o["camp_work"]["trees"]
        trees.append(dict(trees[0], guid=151, x=83, distance=8))
        self.assertEqual(self.plan()["tree_guid"], 150)
        self.assertEqual(self.action(), ("ignite_tree", {"tree_guid":150}))
        self.camp.accepted("buddy1", self.f.row, self.board["tasks"][0], 100)
        trees[0]["status"] = "burning"
        self.assertIsNone(self.plan(now=145))
        self.o["world"].update(day=8, phase="day", seconds_until_next_phase=230)
        for tree in trees:
            tree["status"] = "burnt"
        self.o["work_targets"] = [dict(t, work="CHOP", products=["charcoal"]) for t in trees]
        self.assertEqual(self.plan(now=200)["prefab"], "charcoal")
        self.bag["charcoal"] = 1
        trees.pop(0)
        self.o["work_targets"].pop(0)
        self.assertEqual(self.plan(now=210)["count"], 2)

    def test_overnight_reserves_last_charcoal_and_forgets_world(self):
        self.torch_trip(8)
        self.bag["charcoal"] = 5
        self.assertEqual(self.plan()["tree_guid"], 150)
        task = self.board["tasks"][0]
        self.camp.accepted("buddy1", self.f.row, task, 100)
        self.f.row["current_task_board"] = dict(tasks=[dict(task, status="done")])
        self.o["camp_work"]["trees"][0]["guid"] = 151
        self.o["world"]["seconds_until_next_phase"] = 24
        self.assertIsNone(self.plan(now=151))
        shift = self.camp.projects.shift
        self.assertTrue(shift.overnight[150]["confirmed"])
        shift.observe("other-world", {}, 152)
        self.assertFalse(shift.overnight)

    def test_failed_charcoal_return_releases_route(self):
        self.torch_trip(3)
        self.assertEqual(self.plan()["tree_guid"], 150)
        self.camp.accepted("buddy1", self.f.row, self.board["tasks"][0], 100)
        self.o["camp_work"]["trees"][0]["status"] = "burning"
        self.plan(now=102)
        self.o["camp_work"]["trees"] = []
        self.b["position"]["x"] = 120
        self.o["world"].update(day=4, phase="day", seconds_until_next_phase=230)
        self.assertEqual(self.plan(now=220)["type"], "move_to")
        self.f.row["current_task_board"] = dict(tasks=[dict(self.board["tasks"][0], status="failed")])
        self.assertNotEqual((self.plan(now=225) or {}).get("type"), "move_to")
        self.assertFalse(self.camp.projects.shift.overnight)

    def test_unconfirmed_torch_trip_does_not_send_host_back(self):
        self.torch_trip()
        self.assertEqual(self.plan()["tree_guid"], 150)
        self.camp.accepted("buddy1", self.f.row, self.board["tasks"][0], 100)
        self.b["position"]["x"] = 125
        self.o["camp_work"]["trees"] = []
        self.o["world"].update(day=2, phase="day", seconds_until_next_phase=235)
        self.assertNotEqual((self.plan(now=190) or {}).get("type"), "move_to")
        self.assertFalse(self.camp.projects.shift.overnight)

    def test_night_batch_uses_own_receipts_not_spread(self):
        self.torch_trip()
        self.bag["charcoal"] = 4
        trees = self.o["camp_work"]["trees"]
        trees.append(dict(trees[0], guid=151, x=69))
        self.assertEqual(self.plan()["tree_guid"], 150)
        self.camp.accepted("buddy1", self.f.row, self.board["tasks"][0], 100)
        self.assertIsNone(self.plan(now=101))  # no receipt yet
        trees[0]["status"] = "burning"
        trees.append(dict(trees[0], guid=152, status="burnt", x=84, distance=9))
        self.o["work_targets"] = [dict(trees[-1],work="CHOP",products=["charcoal"])]
        hazards = [dict(kind="fire", guid=150, x=81, z=0, radius=4)]
        self.o["perception"] = dict(hazards=hazards)
        self.assertEqual(self.plan(now=104)["tree_guid"], 151)
        self.assertEqual(self.action(), ("ignite_tree", {"tree_guid":151}))
        self.assertEqual(len(self.o["perception"]["hazards"]), 1)
        self.camp.accepted("buddy1", self.f.row, self.board["tasks"][0], 104)
        trees[0]["status"] = trees[1]["status"] = "burnt"
        hazards.clear()
        trees.append(dict(trees[0], guid=153, status="ignitable", x=75, z=7, distance=7))
        self.assertIsNone(self.plan(now=109))
        self.assertEqual(set(self.camp.projects.shift.overnight), {150,151})
        self.assertEqual(self.bag["charcoal"], 4)

    def test_ignite_batch_checks_retreat_route_and_enemy(self):
        self.torch_trip()
        trees = self.o["camp_work"]["trees"]
        self.assertEqual(self.plan()["tree_guid"], 150)
        self.camp.accepted("buddy1", self.f.row, self.board["tasks"][0], 100)
        trees[0]["status"] = "burning"
        trees.append(dict(trees[0], guid=151, status="ignitable", x=69))
        self.b["position"]["x"] = 76
        trees[1]["distance"] = 7
        self.assertIsNone(self.plan(now=103))
        self.b["position"]["x"] = 75
        trees[1]["distance"] = 6
        hazards = [dict(kind="fire",guid=150,x=81,z=0,radius=4)]
        self.o["perception"] = dict(hazards=hazards)
        self.assertEqual(self.plan(now=105)["tree_guid"], 151)
        hazards.append(dict(kind="hostile",prefab="hound",x=73,z=0,radius=8))
        self.assertIsNone(self.camp.board("buddy1", self.f.row))
        self.assertIsNone(self.plan(now=106))
        hazards.pop()
        trees[1].update(x=79,z=8,distance=8.94)  # path skirts too close to the first fire
        self.assertIsNone(self.plan(now=107))

    def test_night_batch_six_targets_then_stop(self):
        self.torch_trip()
        trees = self.o["camp_work"]["trees"]
        for i in range(6):
            trees[0].update(guid=150+i, x=81+i*16)
            self.b["position"]["x"] = 75+i*16
            self.assertEqual(self.plan(now=100+i*5)["tree_guid"], 150+i)
            task = self.board["tasks"][0]
            self.camp.accepted("buddy1", self.f.row, task, 100+i*5)
            self.f.row["current_task_board"] = dict(tasks=[dict(task,status="done")])
        trees[0].update(guid=170, x=177)
        self.b["position"]["x"] = 171
        self.assertIsNone(self.plan(now=130))
        self.assertEqual(len(self.camp.projects.shift.overnight), 6)
        self.o["world"].update(day=2, phase="day", seconds_until_next_phase=220)
        self.b["position"]["x"] = 181
        trees.clear()
        self.assertEqual(self.plan(now=200)["x"],155)
        self.b["position"]["x"] = 157.4
        trees.extend(dict(guid=g,x=x,z=0,status="burnt",prefab="evergreen",distance=abs(157.4-x))
                     for g,x in ((155,161),(154,145)))
        self.assertEqual(self.plan(now=201)["x"],139)
        self.b["position"]["x"] = 159
        self.assertEqual(self.plan(now=202)["x"],139)

    def test_missing_ignition_receipt_does_not_lock_next_site(self):
        self.torch_trip()
        self.assertEqual(self.plan()["tree_guid"], 150)
        self.camp.accepted("buddy1", self.f.row, self.board["tasks"][0], 100)
        self.o["camp_work"]["trees"][0].update(guid=151, x=69)
        self.assertIsNone(self.plan(now=102))
        self.assertEqual(self.plan(now=111)["tree_guid"],151)
        self.assertFalse(self.camp.projects.shift.overnight)

    def test_day8_outdoor_dusk_trap_survives_model_gate_and_local_dispatch(self):
        from team_capabilities.planning.buddy_advisor_bridge import validate_plan_firewall
        self.b.update(hunger=48, health=150, sanity=200)
        self.o["world"].update(day=8, phase="dusk", seconds_until_next_phase=55)
        self.o["capabilities"].append("deploy_structure_item")
        self.bag["trap"]=1
        self.o["camp_work"]=dict(rabbit_holes=[dict(guid=51,x=85,z=0)])
        target=self.plan()
        self.assertEqual(target,dict(type="deploy_structure_item",prefab="trap",x=85,z=0))
        validate_plan_firewall(self.board,self.f.row,slot="buddy1")
        self.assertEqual(self.action()[0],"deploy_structure_item")
        with self.assertRaises(ValueError):
            validate_plan_firewall(dict(tasks=[dict(target=dict(target,x=83))]),self.f.row)
        self.b.update(hunger=18)
        self.assertNotEqual((self.plan() or {}).get("prefab"),"trap")
        self.b.update(hunger=48)
        self.o["world"]["seconds_until_next_phase"]=7
        self.assertNotEqual((self.plan() or {}).get("prefab"),"trap")
        self.o["world"].update(phase="day", seconds_until_next_phase=44)
        self.assertEqual(self.plan(),target)

    def test_existing_trap_picks_nearest_clear_hole_before_mining(self):
        self.o["capabilities"].append("deploy_structure_item")
        self.bag["trap"]=1
        self.o["camp_work"]=dict(rabbit_holes=[dict(guid=51,x=81,z=0),dict(guid=52,x=78,z=0)])
        self.assertEqual(self.plan(),dict(type="deploy_structure_item",prefab="trap",x=78,z=0))
        op,args=self.action()
        self.assertEqual((op,args["prefab"],args["x"]),("deploy_structure_item","trap",78))
        self.o["camp_work"]["rabbit_holes"][1]["occupied"]=True
        self.assertEqual(self.plan()["x"],81)
        self.o["camp_work"]["rabbit_holes"][0]["collapsed"]=True
        self.assertNotEqual((self.plan() or {}).get("prefab"),"trap")

    def test_no_trap_when_blocked_unsafe_or_out_of_season(self):
        self.o["capabilities"].append("deploy_structure_item")
        self.bag["trap"]=1
        self.o["camp_work"]=dict(rabbit_holes=[dict(guid=51,x=81,z=0)])
        self.assertNotEqual((self.plan(["deploy_structure_item"]) or {}).get("prefab"),"trap")
        self.o["world"]["season"]="spring"
        self.assertNotEqual((self.plan() or {}).get("prefab"),"trap")
        self.o["world"]["season"]="autumn"
        self.o["perception"]=dict(hazards=[dict(kind="hostile",x=79,z=0)])
        self.assertNotEqual((self.plan() or {}).get("prefab"),"trap")

    def test_stow_wood_armor_only_when_pack_can_use_slot(self):
        self.o["capabilities"].append("unequip")
        gear=dict(guid=101,prefab="armorwood",equipped=True,usable=True,slot="body",can_unequip=True)
        self.o["equipment"].append(gear)
        self.assertNotEqual((self.plan() or {}).get("type"),"unequip")
        self.o["recipes"]["backpack"]=recipe("backpack",dict(cutgrass=4,twigs=4),ready=True)
        self.assertEqual(self.plan(),dict(type="unequip",prefab="armorwood"))
        self.assertEqual(self.action(),("unequip",dict(item_guid=101)))
        gear["can_unequip"]=False
        self.assertNotIn((self.plan() or {}).get("prefab"),("armorwood","backpack"))
        gear["equipped"]=False
        self.assertEqual(self.plan()["recipe_id"],"backpack")
        self.assertEqual(self.action(),("craft",dict(recipe_id="backpack")))
        self.o["equipment"].append(dict(guid=103,prefab="backpack",slot="body",equipped=True,usable=True))
        self.assertNotIn((self.plan() or {}).get("prefab"),("armorwood","backpack"))

    def test_helmet_available_alongside_pack(self):
        self.o["equipment"].append(dict(guid=103,prefab="backpack",slot="body",equipped=True,usable=True))
        self.bag.update(pigskin=1,rope=1)
        self.o["recipes"]["footballhat"]=recipe("footballhat",dict(pigskin=1,rope=1),ready=True)
        self.assertEqual(self.plan()["recipe_id"],"footballhat")
        self.assertEqual(self.action(),("craft",dict(recipe_id="footballhat")))
        self.o["equipment"].append(dict(guid=104,prefab="winterhat",slot="head",equipped=True,usable=True))
        self.assertNotEqual((self.plan() or {}).get("prefab"),"footballhat")

    def test_day_eight_resume_charcoal_after_food_then_place_before_trap(self):
        self.bag.update(twigs=8,cutstone=3)
        self.b.update(hunger=61,free_slots=1)
        self.o["world"]["day"]=8
        coal=dict(guid=150,product="charcoal",prefab="charcoal",distance=1,x=76,z=0,kind="pickup",can_take=True)
        self.o["nearby"]=[coal]
        self.assertIsNone(self.plan(busy={"buddy1"}))
        self.o["nearby"]=[]
        self.b.update(position=dict(x=40,z=0),hunger=83)
        route=self.plan(now=117)
        self.assertEqual(route,dict(type="move_to",x=75,z=0,arrival_radius=3))
        self.b["position"]["x"]=75
        self.f.row["current_task_board"]=dict(tasks=[dict(id="return",status="done",target=route)])
        self.o["nearby"]=[dict(coal,guid=151)]
        self.o["world"]["seconds_until_next_phase"]=38
        self.assertEqual(self.plan(now=133)["pickup_guid"],151)
        self.assertEqual(self.action(),("collect",dict(target_guid=151)))
        self.o["world"]["seconds_until_next_phase"]=140
        self.o["nearby"]=[]
        self.bag.update(charcoal=6,trap=1)
        self.o["capabilities"].append("deploy_structure_item")
        self.o["camp_work"]=dict(rabbit_holes=[dict(guid=51,x=78,z=0)])
        self.assertEqual(self.plan(now=145)["x"],0)
        self.b["position"]["x"]=0
        self.o["recipes"]["cookpot"].update(ready=True,reason="")
        self.assertEqual(self.plan(now=167)["prefab"],"cookpot")
        self.assertEqual(self.action()[0],"place")

    def test_charcoal_return_does_not_loop(self):
        self.o["nearby"]=[dict(guid=34,product="charcoal",prefab="charcoal",distance=1,
                               x=76,z=0,kind="pickup",can_take=True)]
        self.plan(busy={"buddy1"})
        shift=self.camp.projects.shift
        self.assertIsNotNone(shift.charcoal_site)
        self.o["nearby"]=[]
        self.b["position"]["x"]=40
        route=self.plan(now=110)
        self.assertEqual(route["x"],75)
        self.f.row["current_task_board"]=dict(tasks=[dict(id="return",status="failed",target=route)])
        self.assertNotEqual(self.plan(now=120),route)
        self.assertIsNone(shift.charcoal_site)
        self.assertNotEqual(self.plan(now=130),route)

    def test_discard_failed_pickup_only_and_use_fresh_target(self):
        drop=dict(guid=20,product="charcoal",prefab="charcoal",distance=1,x=76,z=0,kind="pickup",can_take=True)
        self.o["nearby"]=[drop,dict(drop,guid=21,distance=2,x=77)]
        self.assertEqual(self.plan()["pickup_guid"],20)
        self.f.row["current_task_board"]=dict(tasks=[dict(self.board["tasks"][0],status="failed")])
        self.assertEqual(self.plan(now=104)["pickup_guid"],21)
        self.assertEqual(self.action(),("collect",{"target_guid":21}))
        shift=self.camp.projects.shift
        self.assertIsNotNone(shift.charcoal_site)
        shift.observe("new",{},105)
        self.assertIsNone(shift.charcoal_site)

    def test_ai_owns_fire_and_can_replace_blocked_inventory(self):
        from executor.board_contract import validate_team_plan
        from team_capabilities.planning.buddy_advisor_bridge import validate_plan_firewall
        from team_capabilities.survival.buddy_evening import check_plan
        self.tree()
        self.bag.update(charcoal=2,cutstone=3,twigs=9)
        self.client.external_backend = object()
        self.assertNotEqual((self.plan() or {}).get("type"),"ignite_tree")
        self.f.row["current_task_board"]=dict(tasks=[dict(id="day12_pot_charcoal", status="blocked",
            blocked_reason="ignitable_tree_found",priority=1,title="补炭",depends_on=[],
            target=dict(type="inventory",prefab="charcoal",count=6,allow_search=True))])
        self.assertNotEqual((self.plan(now=130) or {}).get("type"),"ignite_tree")
        raw = dict(reply="这棵可以烧。",cancel_task_ids=["day12_pot_charcoal"],
                   tasks=[dict(id="fire",type="ignite_tree",tree_guid=150,priority=1)])
        ctx = dict(members=self.f.rows,request_ids=["buddy1"])
        plan = validate_team_plan(dict(assignments=dict(buddy1=raw)),ctx)["assignments"][0]["plan"]
        check_plan(plan,self.f.row)
        validate_plan_firewall(plan,self.f.row,slot="buddy1",cfg=self.cfg)
        runner=CompanionTasks()
        runner.adopt(plan,self.o)
        self.assertEqual(runner.next_action(self.o)[1:],("ignite_tree",{"tree_guid":150}))
        shift = self.camp.projects.shift
        self.f.row["current_task_board"] = dict(tasks=[dict(plan["tasks"][0],status="in_progress")])
        shift.observe(self.o["world"]["world_id"],self.f.rows,131)
        self.assertNotIn(150,shift.overnight)
        self.o["camp_work"]["trees"][0].update(status="burning")
        shift.observe(self.o["world"]["world_id"],self.f.rows,132)
        self.assertTrue(shift.overnight[150]["confirmed"])
        self.assertEqual(self.bag["charcoal"],2)
        self.o["camp_work"]["trees"][0].update(status="unsafe",unsafe_reason="near_player")
        with self.assertRaises(ValueError):
            validate_plan_firewall(plan,self.f.row,slot="buddy1",cfg=self.cfg)

    def test_charcoal_search_hands_off_to_local_ignition_only(self):
        self.day_eight()
        self.o["nearby"]=[]
        self.assertEqual(self.plan()["prefab"],"charcoal")
        job=dict(self.board["tasks"][0],status="blocked",blocked_reason="ignitable_tree_found")
        self.camp.accepted("buddy1",self.f.row,job,100)
        self.f.row["current_task_board"]=dict(tasks=[job])
        self.b["position"]["x"]=75
        self.o["camp_work"]["trees"]=[dict(guid=300,x=81,z=0,distance=6,prefab="evergreen",status="ignitable")]
        self.assertEqual(self.plan(now=131),dict(type="ignite_tree",tree_guid=300))
        self.assertEqual(self.board["cancel_task_ids"],[job["id"]])
        self.assertEqual(self.action(),("ignite_tree",{"tree_guid":300}))
        self.f.row["interaction"]["instruction"]="stay"
        self.assertIsNone(self.plan(now=132))
        self.f.row["interaction"].pop("instruction")
        job["id"]="manual"
        self.assertIsNone(self.plan(now=133))

    def test_recipe_scan_gap_keeps_goal_but_cannot_place(self):
        from team_capabilities.camp.solo_kitchen import pot_reminder, stage
        self.o["recipes"].pop("cookpot")
        self.b["position"]["x"]=0
        self.bag.update(charcoal=6,cutstone=3)
        self.assertNotEqual((self.plan() or {}).get("prefab"),"cookpot")
        self.assertEqual(stage(self.f.row),"build")
        self.assertIn("建议",pot_reminder(self.f.row))
        self.o["places"]["buildings"].append(dict(id="building:23",status="observed",prefab="cookpot",x=1,z=1))
        self.assertEqual(stage(self.f.row),"meals")
        self.assertIsNone(pot_reminder(self.f.row))

    def day_eight(self):
        self.tree()
        self.bag.clear()
        self.bag.update(log=4,twigs=8,axe=1,abigail_flower=1,shovel=1,spear=1,armorwood=1,
                        trap=1,torch=2,flint=2,cutgrass=5,seeds=1,cutstone=3,rocks=2,goldnugget=1)
        self.b.update(hunger=95,free_slots=1,position=dict(x=0,z=0))
        self.o["world"].update(day=8,remaining_days_in_season=13)
        self.o["capabilities"] += ["drop_item","unequip"]
        self.o["camp_work"]["trees"]=[]
        self.o["nearby"]=[dict(guid=540,x=1,z=1,distance=1.4,kind="pickup",
                               product="backpack",prefab="backpack",can_take=True)]
        self.o["perception"].update(cell_size=4,tile_ids={"ROCKY":301,"FOREST":307},
            cells=[dict(gx=i,gz=0,land=True,room_type="BGForest" if i>0 else "START",
                        tile=307 if i>0 else 301) for i in (-1,0,1)],
            points=[dict(id=str(i),x=i*4,z=0) for i in (-1,1)])

    def test_recover_ground_pack_then_depart_for_charcoal_with_last_gold(self):
        self.day_eight()
        self.assertEqual(self.plan()["pickup_guid"],540)
        self.assertEqual(self.action(),("collect",dict(target_guid=540)))
        self.o["nearby"]=[]
        self.bag["backpack"]=1
        pack=dict(guid=540,prefab="backpack",slot="body",usable=True,equipped=False)
        self.o["equipment"].append(pack)
        self.assertEqual(self.plan(now=101),dict(type="equip",prefab="backpack"))
        self.assertEqual(self.action(),("equip",dict(item_guid=540)))
        pack["equipped"]=True
        self.assertEqual(self.plan(now=102)["prefab"],"charcoal")
        op,args=self.action()
        self.assertEqual((op,args["products"],args["x"]),("search",["charcoal"],4))
        self.o["camp_work"]["trees"]=[dict(guid=42,x=6,z=0,distance=6,prefab="evergreen",status="ignitable")]
        self.assertEqual(self.plan(now=103)["type"],"explore")
        self.assertEqual(self.action()[1]["products"],[])

    def test_backpack_craft_rechecks_armor_before_spending_materials(self):
        self.day_eight()
        self.o["nearby"] = []
        self.bag.update(twigs=15, cutgrass=20, cutstone=1)
        self.o["recipes"]["backpack"] = recipe("backpack", dict(cutgrass=4, twigs=4), ready=True)
        self.assertEqual(self.plan()["recipe_id"], "backpack")
        armor = dict(guid=101, prefab="armorwood", equipped=True, usable=True, slot="body", can_unequip=True)
        self.o["equipment"].append(armor)
        for host in (True, False):
            self.o["host_manager"] = host
            armor["equipped"] = True
            c = CompanionTasks()
            c.adopt(validate_plan(self.board, self.f.row), self.o)
            task, op, args = c.next_action(self.o)
            self.assertEqual((op, args), ("unequip", dict(item_guid=101)))
            c.note_action(task, op, args)
            self.assertNotEqual(c.next_action(self.o)[1], "craft")
            armor["equipped"] = False
            self.assertEqual(c.next_action(self.o)[1:], ("craft", dict(recipe_id="backpack")))

    def test_backpack_craft_does_not_strip_armor_in_danger_or_when_full(self):
        self.day_eight()
        self.o["nearby"] = []
        self.bag.update(twigs=15, cutgrass=20, cutstone=1)
        self.o["recipes"]["backpack"] = recipe("backpack", dict(cutgrass=4, twigs=4), ready=True)
        self.assertEqual(self.plan()["recipe_id"], "backpack")
        armor = dict(guid=101, prefab="armorwood", equipped=True, usable=True, slot="body", can_unequip=False)
        self.o["equipment"].append(armor)
        for can_stow in (False, True):
            armor["can_unequip"] = can_stow
            self.o["enemies"] = [dict(prefab="hound", distance=2)] if can_stow else []
            c = CompanionTasks()
            c.adopt(validate_plan(self.board, self.f.row), self.o)
            self.assertEqual(c.next_action(self.o)[1:], ("needs_replan", dict(reason="body_slot_occupied")))

    def test_backpack_craft_timeout_recovers_without_second_craft(self):
        self.day_eight()
        drop=self.o["nearby"].pop()
        self.bag.update(twigs=15,cutgrass=20,cutstone=1)
        self.o["recipes"]["backpack"]=recipe("backpack",dict(cutgrass=4,twigs=4),ready=True)
        self.assertEqual(self.plan()["recipe_id"],"backpack")
        c=CompanionTasks()
        c.adopt(validate_plan(self.board,self.f.row),self.o)
        task,op,args=c.next_action(self.o)
        self.assertEqual(op,"craft")
        c.note_action(task,op,args)
        armor=dict(guid=101,prefab="armorwood",equipped=True,usable=True,slot="body",can_unequip=True)
        self.o["equipment"].append(armor)
        self.o["nearby"]=[drop]
        self.assertTrue(c.on_result(task["id"],dict(status="failed",reason="action_timeout"),self.o))
        self.assertEqual(c.next_action(self.o)[1:],("unequip",dict(item_guid=101)))
        c.note_action(task,"unequip",dict(item_guid=101))
        armor["equipped"]=False
        self.assertEqual(c.next_action(self.o)[1:],("collect",dict(target_guid=540)))
        self.bag["backpack"]=1
        self.assertEqual(c.next_action(self.o)[1],"completed")

    def test_charcoal_not_deferred_for_solo_and_no_duplicate_pack_advice(self):
        from team_capabilities.camp.buddy_camp import _production,base_plan
        self.day_eight()
        self.plan()
        row=self.f.row
        hh=row["household"]
        self.o["recipes"]["backpack"]=recipe("backpack",dict(cutgrass=4,twigs=4),ready=True)
        advice,skip=_production(row,{},"buddy1",None,hh,[])
        self.assertNotIn("cookpot",skip)
        self.assertEqual(advice["可选一步"][0]["id"],"cookpot")
        self.assertEqual(advice["可选一步"][0]["本人缺料"],{"charcoal":6})
        home=base_plan(self.o,{},[],household=hh,skip=skip)
        self.assertEqual(home["按序推进"][0]["项目"],"cookpot")
        self.assertNotIn("backpack",[item["项目"] for item in home["按序推进"]])
        self.o["host_manager"]=False
        self.assertIn("cookpot",_production(row,{},"buddy1",None,hh,[])[1])

    def test_no_gold_or_pack_drop_and_no_unsafe_recovery(self):
        self.day_eight()
        self.b.update(free_slots=0)
        self.o["nearby"][0]["private"]=True
        self.bag["backpack"]=1
        step=self.plan() or {}
        self.assertNotIn(step.get("prefab"),("goldnugget","backpack"))
        self.bag.pop("backpack")
        self.assertNotEqual((self.plan() or {}).get("pickup_guid"),540)
        self.o["nearby"][0].update(private=False,can_take=False)
        self.assertNotEqual((self.plan() or {}).get("pickup_guid"),540)
        self.b.update(free_slots=1)
        self.o["nearby"]=[]
        self.cfg["controlled_charcoal"]=False
        self.assertNotEqual((self.plan() or {}).get("prefab"),"charcoal")
        self.cfg["controlled_charcoal"]=True
        self.b["hunger"]=30
        self.assertNotEqual((self.plan() or {}).get("prefab"),"charcoal")

    def test_tool_then_isolated_tree_and_revalidate_before_lighting(self):
        self.bag["rocks"] = 9
        self.assertEqual(self.plan()["recipe_id"],"axe")
        self.tree()
        self.assertEqual(self.plan()["tree_guid"],150)
        self.assertEqual(self.action(),("ignite_tree",{"tree_guid":150}))
        self.o["world"]["israining"] = True
        self.assertIsNone(self.camp.board("buddy1",self.f.row))
        self.assertIsNone(self.plan())
        self.o["world"]["israining"] = False
        self.assertIsNone(self.plan(["equip"]))
        self.assertIsNone(self.plan(["ignite_tree"]))
        self.cfg["controlled_charcoal"] = False
        self.assertIsNone(self.plan())

    def test_cooldown_and_recover_burnt_wood(self):
        self.tree()
        self.assertEqual(self.plan()["type"],"ignite_tree")
        self.camp.accepted("buddy1",self.f.row,self.board["tasks"][0],100)
        self.assertIsNone(self.plan(now=104))
        self.o["camp_work"]["trees"][0]["status"] = "burning"
        self.assertFalse(self.plan(now=105)["allow_search"])
        self.o["camp_work"]["trees"][0]["status"] = "burnt"
        self.o["work_targets"] = [dict(guid=150,work="CHOP",prefab="evergreen",products=["charcoal"],distance=6)]
        self.assertEqual(self.plan(now=110)["source_prefabs"],["evergreen"])

    def test_no_fire_near_home_and_bounded_search(self):
        self.tree()
        self.b["position"]["x"] = 0
        self.o["camp_work"]["trees"][0]["x"] = 6
        self.assertEqual(self.plan()["type"],"explore")
        self.assertLessEqual(self.board["tasks"][0]["search_budget_seconds"],32)
        self.o["camp_work"]["trees"] = []
        self.assertTrue(self.plan()["allow_search"])
        self.assertLessEqual(self.board["tasks"][0]["search_budget_seconds"],32)

    def test_no_remote_place_then_cut_place_and_cook_only_verified_meal(self):
        self.bag.update(rocks=9,charcoal=6)
        self.assertEqual(self.plan()["type"],"move_to")
        self.b["position"]["x"] = 0
        for i in range(3):
            self.assertEqual(self.plan()["count"],i+1)
            self.assertEqual(self.action(),("craft",{"recipe_id":"cutstone"}))
            self.bag.update(cutstone=i+1,rocks=6-i*3)
        self.o["recipes"]["cookpot"].update(ready=True,reason="")
        self.assertIsNone(self.plan(["place"]))
        self.assertEqual(self.plan()["prefab"],"cookpot")
        self.assertEqual(self.action()[0],"place")
        pot = dict(id="building:93",status="observed",prefab="cookpot",x=2,z=3,arrived=True)
        self.o["places"]["buildings"].append(pot)
        self.assertIsNone(self.plan())
        self.bag.update(berries=5,monstermeat=1)
        fixture = dict(building_id=pot["id"],prefab="cookpot",phase="closed",items=[],contents_known=True)
        self.o["camp_work"] = dict(available=True,fixtures=[fixture],
            meals=[dict(product="meatballs",ingredients=["berries"]*3+["monstermeat"])])
        self.assertEqual(self.plan()["product"],"meatballs")
        self.assertEqual(self.action()[0],"cook_load")
        self.f.pick()
        self.assertEqual(self.plan()["product"],"meatballs")
        self.assertFalse(self.client.offers)
        fixture["items"] = [dict(prefab="berries",count=1)]
        self.assertIsNone(self.plan())
        self.assertIn("buddy1",self.client.offers)

    def test_guardrails(self):
        self.assertIsNone(self.plan(busy=["buddy1"]))
        self.b.update(free_slots=0)
        self.assertIsNone(self.plan())
        self.b.update(free_slots=4,hunger=40)
        self.assertIsNone(self.plan())
        self.b.update(hunger=140)
        self.f.row["active_task_id"] = "owner"
        self.assertIsNone(self.plan())
        self.f.row.pop("active_task_id")
        self.o["host_manager"] = False
        self.assertIsNone(self.plan())
        self.o["host_manager"] = True
        self.cfg["solo_wendy"] = False
        self.assertIsNone(self.plan())

    def test_loaded_builder_can_still_return_and_consume_materials(self):
        self.bag.update(axe=1,nitre=4,monstermeat=1,trap=1,goldnugget=1,abigail_flower=1,shovel=1,
                        pickaxe=1,cutstone=3,charcoal=6)
        self.b["free_slots"] = 0
        self.o["recipes"]["cookpot"].update(ready=True,reason="")
        self.assertEqual(self.plan()["type"],"move_to")
        self.b["position"]["x"] = 0
        self.assertEqual(self.plan()["prefab"],"cookpot")

    def test_no_ore_or_sticks_still_yields_a_bounded_task(self):
        self.f.pick()
        self.o["work_targets"] = []
        target = self.plan()
        self.assertEqual(target["prefab"],"rocks")
        self.assertTrue(target["allow_search"])
        self.assertLessEqual(self.board["tasks"][0]["search_budget_seconds"],32)
        self.bag.update(rocks=9,twigs=2)
        self.assertEqual(self.plan()["prefab"],"twigs")
