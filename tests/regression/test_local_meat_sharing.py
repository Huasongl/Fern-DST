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

    def test_guard_picks_up_own_meal_before_gift(self):
        self.g["position"]=dict(x=-111,z=227)
        self.rows["buddy4"]["observation"]["nearby"]=[
            dict(guid=3987,product="froglegs",prefab="froglegs",can_take=True,
                 distance=1,kind="pickup",x=-110,z=227)]
        self.sync()
        orders=CampDispatch().plan(self.rows,1,{},cfg={"independent_squad":True})
        self.assertEqual(orders["buddy4"][1]["pickup_guid"],3987)
        self.assertFalse(any(t["type"]=="give_buddy" for _,t in orders.values()))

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
