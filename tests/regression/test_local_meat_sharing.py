"""The dialogue is flavor; sharing must not create an autonomous pursuit."""
from unittest import TestCase

from .test_squad4_handoff_and_evening import make_squad4, sync_household
from team_capabilities.planning.food_handoff import check_sharing
from team_capabilities.camp.buddy_camp_pantry import CampPantry
from team_capabilities.combat.buddy_hunts import route
from team_capabilities.camp.buddy_camp_dispatch import CampDispatch
from team_capabilities.execution.buddy_rendezvous import plan_rendezvous
from team_capabilities.survival.buddy_ration20 import ration


class LocalSharing(TestCase):
    def stranded(self):
        r=self.rows["buddy4"]
        self.g.update(position=dict(x=-332.01,z=-216.01),hunger=44,health=200,health_max=200,
                      inventory=dict(torch=1,pickaxe=1,log=2))
        o=r["observation"]
        o["capabilities"]=list(set(o["capabilities"])|{"move","search"})
        o["perception"].update(cell_size=4,points=[],walkable_points=0,cells=[
            dict(gx=-83,gz=-54,land=True),dict(gx=-82,gz=-54,land=True),
            dict(gx=-83,gz=-53,land=False),dict(gx=-84,gz=-54,land=False)])
        r["review_reason"]="search_or_prerequisite_blocked"
        r["current_task_board"]=dict(tasks=[
            dict(id="bank",title="核实池塘",status="blocked",target=dict(type="move_to",x=-383.89,z=-64.11)),
            dict(id="legs",title="捡肉",status="blocked",target=dict(type="inventory",prefab="froglegs",count=1,allow_search=False))])
        return r

    def test_stranded_hunter_steps_inland_without_cancelling_the_pond(self):
        from team_capabilities.execution.buddy_forage import Forager
        r=self.stranded()
        a=Forager("buddy4")
        patch=a.patch(r,100)
        self.assertTrue(patch)
        self.assertEqual(patch["cancel_task_ids"],[])
        self.assertEqual(patch["tasks"][0]["target"],dict(type="move_to",x=-328,z=-216,arrival_radius=2))

    def test_blocked_hunt_loot_beats_reposition(self):
        from team_capabilities.execution.buddy_forage import Forager
        r=self.stranded()
        r["observation"]["nearby"]=[dict(guid=3987,product="froglegs",prefab="froglegs",
            can_take=True,distance=1,kind="pickup",x=-331,z=-216)]
        patch=Forager("buddy4").patch(r,100)
        self.assertEqual(patch["tasks"][0]["target"]["pickup_guid"],3987)

    def test_native_waypoint_replaces_only_the_failed_local_step(self):
        from team_capabilities.execution.buddy_forage import Forager, PREFIX
        r=self.stranded()
        r["observation"]["perception"].update(walkable_points=2,
            points=[dict(x=-328,z=-216),dict(x=-326,z=-212)])
        r["current_task_board"]["tasks"].append(dict(id=PREFIX+"stale",title="核实猎场",
            status="blocked",target=dict(type="move_to",x=-328,z=-216)))
        a=Forager("buddy4")
        a.hunt_steps=[(105,dict(x=-328,z=-216))]
        patch=a.patch(r,100)
        self.assertEqual(patch["cancel_task_ids"],[PREFIX+"stale"])
        self.assertEqual(patch["tasks"][0]["target"]["x"],-326)

    def test_no_blind_move_for_hazard_or_active_job(self):
        from team_capabilities.execution.buddy_forage import Forager
        r=self.stranded()
        r["observation"]["perception"]["hazards"]=[dict(prefab="knight",x=-327,z=-216,radius=8)]
        self.assertFalse(Forager("buddy4").patch(r,100))
        r["observation"]["perception"]["hazards"]=[]
        r["active_task_id"]="bank"
        self.assertFalse(Forager("buddy4").patch(r,100))

    def setUp(self):
        self.rows=make_squad4()
        for r in self.rows.values():
            r["_independent_cook"]=True
            r["observation"]["world"]["day"]=2
        self.w=self.rows["buddy1"]["observation"]["buddy"]
        self.g=self.rows["buddy4"]["observation"]["buddy"]
        self.g.update(hunger=8, hunger_max=120, inventory={"torch":1},position=dict(x=-102,z=247))
        self.w.update(inventory={"froglegs":3, "berries":4},position=dict(x=-113,z=227))
        self.give=dict(id="portion",target=dict(type="give_buddy",target_buddy_id="buddy4",prefab="froglegs",count=1))
        self.sync()

    def sync(self):
        self.hh=sync_household(self.rows)

    def test_banter_never_schedules_work(self):
        check_sharing(dict(reply="我去接肉啦",tasks=[dict(id="mine",target=dict(type="inventory",prefab="rocks"))]),"buddy4",self.rows)
        check_sharing(dict(kind="agent_reply",reply="过来接肉啊"),"buddy1",self.rows)

    def test_no_crossing_paths_or_waiting_on_other_inventory(self):
        for slot,task in [("buddy1",self.give),
                          ("buddy1",dict(id="day2_rescue_leg_02",target=dict(type="move_to",x=-114.59,z=225.99))),
                          ("buddy4",dict(id="day2_meat_rescue_03",target=dict(type="move_to",x=-101.8,z=249.8))),
                          ("buddy4",dict(id="go",target=dict(type="move_to",**self.w["position"]))),
                          ("buddy4",dict(id="day2_rescue_froglegs_01",target=dict(type="inventory",prefab="froglegs",allow_search=False)))]:
            with self.subTest(task=task),self.assertRaises(ValueError):
                check_sharing(dict(tasks=[task]),slot,self.rows)

    def test_local_gift_only_if_idle_and_same_world(self):
        self.g["position"]=dict(x=-111,z=227)
        check_sharing(dict(tasks=[self.give]),"buddy1",self.rows)
        with self.assertRaises(ValueError):
            check_sharing(dict(tasks=[dict(self.give,target=dict(self.give["target"],count=3))]),"buddy1",self.rows)
        self.rows["buddy1"]["active_task_id"]="cooking"
        with self.assertRaises(ValueError):
            check_sharing(dict(tasks=[self.give]),"buddy1",self.rows)
        self.rows["buddy1"]["active_task_id"]=None
        self.rows["buddy4"]["observation"]["world"]["world_id"]="elsewhere"
        with self.assertRaises(ValueError):
            check_sharing(dict(tasks=[self.give]),"buddy1",self.rows)

    def test_explicit_player_orders_and_light_unchanged(self):
        check_sharing(dict(tasks=[dict(id="lamp",target=dict(self.give["target"],prefab="torch"))]),"buddy1",self.rows)
        self.rows["buddy1"]["interaction"]["instruction"]="give"
        check_sharing(dict(tasks=[self.give]),"buddy1",self.rows)

    def test_routine_restocks_are_not_a_rescue(self):
        for r in self.rows.values():
            r["observation"]["world"]["day"]=5
        self.sync()
        order = CampPantry().orders(self.rows,1,{}).get("buddy1")
        self.g["hunger"]=120
        self.sync()
        self.assertEqual(order, CampPantry().orders(self.rows,1,{}).get("buddy1"))
        self.assertEqual(order["type"], "return_home")

    def test_garden_edge_one_step_then_share_only_after_rechecking(self):
        host=self.rows["buddy2"]["observation"]["buddy"]
        host.update(position=dict(x=3.73,z=4.72),hunger=67,hunger_max=150,inventory=dict(drumstick=2))
        self.g.update(position=dict(x=0,z=0),hunger=15,inventory=dict(log=2,cutgrass=6,torch=1))
        for row in self.rows.values():
            row["observation"]["capabilities"]=list(set(row["observation"]["capabilities"])|{"move","give_buddy"})
        dispatch=CampDispatch()
        def plan(t):
            self.sync()
            return dispatch.plan(self.rows,t,{},cfg={"independent_squad":True})
        first=plan(1)
        step=first["buddy4"][1]
        self.assertEqual(step["type"],"move_to")
        self.assertFalse(any(t["type"]=="give_buddy" for _,t in first.values()))
        self.assertTrue(dispatch.board("buddy4",self.rows["buddy4"]))
        self.assertNotEqual(plan(2).get("buddy4",(None,None))[1],step)
        self.g["position"]=dict(x=step["x"],z=step["z"])
        self.assertEqual(plan(4)["buddy2"][1],dict(type="give_buddy",target_buddy_id="buddy4",prefab="drumstick",count=1))
        host["inventory"]["drumstick"]=1
        self.assertNotIn("give_buddy",[t["type"] for _,t in plan(5).values()])
        host["inventory"]["drumstick"]=2
        self.g["position"]=dict(x=0,z=0)
        self.rows["buddy2"]["active_task_id"]="farm"
        self.assertNotEqual(plan(80).get("buddy4",(None,None))[1],step)
        self.rows["buddy2"]["active_task_id"]=None
        self.rows["buddy4"]["observation"]["nearby"]=[dict(guid=3987,product="froglegs",prefab="froglegs",
            can_take=True,distance=1,kind="pickup",x=1,z=0)]
        self.assertEqual(plan(85)["buddy4"][1]["pickup_guid"],3987)
        self.rows["buddy4"]["observation"]["nearby"]=[]
        host["position"]=dict(x=40,z=0)
        self.assertNotEqual(plan(90).get("buddy4",(None,None))[1],step)

    def test_short_camp_step_for_stalled_hunger(self):
        self.w.update(position=dict(x=5,z=-2),hunger=130,inventory=dict(froglegs=1,smallmeat=1,drumstick=1,berries=5))
        self.g.update(position=dict(x=6.35,z=1.9),hunger=2)
        for r in self.rows.values():
            o=r["observation"]
            o["world"].update(day=5,phase="day",seconds_until_next_phase=200)
            o["capabilities"]=list(set(o["capabilities"])|{"move","give_buddy"})
        goal=dict(id="d5_urgent_hunger",status="blocked",target=dict(type="hunger_ratio"))
        self.rows["buddy4"]["current_task_board"]["tasks"]=[goal]
        donor=dict(id="d4_fire_seed",status="blocked",target=dict(type="inventory",prefab="seeds",count=1,allow_search=False))
        self.rows["buddy1"]["current_task_board"]["tasks"]=[donor]
        self.sync()
        def plan():
            d=CampDispatch()
            orders=d.plan(self.rows,1,{},cfg={"independent_squad":True})
            for k in orders:
                if k=="buddy4":
                    self.assertNotIn(goal["id"],d.board(k,self.rows[k])["cancel_task_ids"])
            return {k:t for k,(_,t) in orders.items()}
        step=plan().get("buddy4",{})
        self.assertEqual(step.get("type"),"move_to",step)
        donor["status"]="ready"
        self.assertNotEqual(plan().get("buddy4"),step)
        donor["status"]="blocked"
        self.g["position"]=dict(x=step["x"],z=step["z"])
        self.sync()
        self.assertEqual(plan()["buddy1"]["type"],"give_buddy")

    def test_night_torch_one_step_for_two_drumsticks(self):
        self.w.update(position=dict(x=1.05,z=-1.16),hunger=95,inventory=dict(drumstick=2,torch=1))
        self.g.update(position=dict(x=.31,z=4.15),hunger=5,inventory=dict(torch=1))
        for r in self.rows.values():
            o=r["observation"]
            o["world"].update(day=4,phase="night",seconds_until_next_phase=48)
            o["capabilities"]=list(set(o["capabilities"])|{"move","give_buddy"})
            o["equipment"]=[dict(prefab="torch",usable=True,equipped=True,fuel_percent=.75)]
        def plan():
            self.sync()
            return {k:t for k,(_,t) in CampDispatch().plan(self.rows,1,{},cfg={"independent_squad":True}).items()}
        step=plan().get("buddy4",{})
        self.assertEqual(step.get("type"),"move_to",step)
        self.rows["buddy4"]["observation"]["equipment"][0]["equipped"]=False
        self.assertNotEqual(plan().get("buddy4"),step)
        self.rows["buddy4"]["observation"]["equipment"][0]["equipped"]=True
        self.g["position"]=dict(x=step["x"],z=step["z"])
        self.assertEqual(plan().get("buddy1"),dict(type="give_buddy",target_buddy_id="buddy4",prefab="drumstick",count=1))
        self.rows["buddy1"]["active_task_id"]="mining"
        self.assertNotIn("buddy1",plan())

    def test_pass_by_meal_outside_camp(self):
        self.g["position"]=dict(x=-111,z=227)
        self.sync()
        self.assertEqual(CampPantry().orders(self.rows,1,{}).get("buddy1"),self.give["target"])

    def test_dispatch_does_not_preempt_work(self):
        self.g["position"]=dict(x=-111,z=227)
        self.sync()
        for busy in ("buddy1","buddy4",None):
            with self.subTest(busy=busy):
                for slot, r in self.rows.items():
                    r["active_task_id"]="mining" if slot == busy else None
                dispatch=CampDispatch()
                dispatch.plan(self.rows,1,{},cfg={"independent_squad":True})
                gifts=[t for _,t in dispatch.orders.values() if t["type"]=="give_buddy"]
                self.assertEqual(gifts,[] if busy else [self.give["target"]])

    def test_stalled_hunger_at_fire_can_receive_one_meal_without_a_trip(self):
        self.w.update(position=dict(x=0,z=0),hunger=130)
        self.g.update(position=dict(x=0,z=2),hunger=5)
        for r in self.rows.values():
            o=r["observation"]
            o["world"].update(phase="night",seconds_until_next_phase=45)
            o["equipment"]=[dict(prefab="torch",usable=True,equipped=True)]
            o["refueling"]=dict(targets=[dict(building_id="building:42",prefab="campfire",lit=True,distance=2)])
        goal=dict(id="emergency_meal",status="blocked",target=dict(type="hunger_ratio"))
        self.rows["buddy4"]["current_task_board"]["tasks"]=[goal]
        self.sync()
        def receives():
            orders=CampDispatch().plan(self.rows,1,{},cfg={"independent_squad":True})
            return any(t==self.give["target"] for _,t in orders.values())
        self.assertTrue(receives())
        self.assertEqual(goal["status"],"blocked")
        self.rows["buddy1"]["active_task_id"]="refuel"
        self.assertFalse(receives())
        self.rows["buddy1"]["active_task_id"]=None
        goal["status"]="ready"
        self.assertFalse(receives())
        goal["status"]="blocked"
        self.g["position"]=dict(x=0,z=6)
        self.sync()
        self.assertFalse(receives())

    def test_guard_picks_up_own_meal_before_gift(self):
        self.g["position"]=dict(x=-111,z=227)
        self.rows["buddy4"]["observation"]["nearby"]=[
            dict(guid=3987,product="froglegs",prefab="froglegs",can_take=True,
                 distance=1,kind="pickup",x=-110,z=227)]
        self.sync()
        orders=CampDispatch().plan(self.rows,1,{},cfg={"independent_squad":True})
        self.assertEqual(orders["buddy4"][1]["pickup_guid"],3987)
        self.assertFalse(any(t["type"]=="give_buddy" for _,t in orders.values()))

    def test_dusk_pit_meal_between_jobs_and_after_torch_failure(self):
        self.w.update(position=dict(x=.15,z=-.71),hunger=139,inventory=dict(
            froglegs=2,smallmeat=2,berries_juicy=1,carrot=2,torch=1))
        self.g.update(position=dict(x=1.56,z=-1.45),hunger=6,inventory=dict(axe=1,torch=1))
        for r in self.rows.values():
            o=r["observation"]
            o["world"].update(phase="dusk",seconds_until_next_phase=14)
            o["buddy"]["in_light"]=True
            o["places"]["buildings"]=[dict(id="building:42",prefab="firepit",status="observed",x=4,z=-5)]
            o["refueling"]=dict(targets=[dict(building_id="building:42",prefab="firepit",lit=True,distance=5)])
        def plan():
            self.sync()
            return CampDispatch().plan(self.rows,1,{},cfg={"independent_squad":True})
        def gift():
            return plan().get("buddy1",(None,{}))[1].get("type")=="give_buddy"
        self.assertTrue(gift())
        o=self.rows["buddy4"]["observation"]
        job=dict(id="0_snack_torch",status="blocked",target=dict(type="equip",prefab="torch"))
        self.rows["buddy4"]["current_task_board"]["tasks"]=[job]
        self.g["inventory"].pop("torch")
        for r in self.rows.values():r["observation"]["world"].update(phase="night")
        self.assertTrue(gift())
        self.assertEqual(job["status"],"blocked")
        self.g["in_light"]=False
        self.assertFalse(gift())
        self.g["in_light"]=True
        self.g["inventory"]["froglegs"]=1
        o["foods"]=[dict(prefab="froglegs",count=1,hunger_delta=12.5)]
        self.assertEqual(plan()["buddy4"][1]["type"],"move_to")
        o["refueling"]["targets"][0]["lit"]=False
        self.assertNotEqual(plan().get("buddy4",(None,{}))[1].get("type"),"move_to")

    def test_partial_roster_does_not_restore_delivery_trips(self):
        partial = {s:r for s,r in self.rows.items() if s != "buddy3"}
        for pos in (dict(x=-102,z=247),dict(x=22,z=80)):
            self.g["position"]=pos
            self.sync()
            self.assertNotIn("buddy1",ration(partial))
            advice = plan_rendezvous(partial["buddy1"]["observation"],partial["buddy4"]["observation"],
                                     household=self.hh,manager_slot="buddy4")
            self.assertNotEqual(advice["mode"],"emergency_rescue")

    def test_no_recall_or_meetup_for_guard(self):
        self.assertNotIn("buddy1",CampPantry().orders(self.rows,1,{}))
        self.assertIsNone(route(self.rows["buddy1"],"buddy1",()))
        self.w["position"]=dict(x=-4,z=0)
        self.g["position"]=dict(x=4,z=0)
        self.sync()
        self.assertFalse(any(t["type"]=="move_to" for t in CampPantry().orders(self.rows,2,{}).values()))
