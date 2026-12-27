"""Synthetic four-player camp and board boundary. No game, network or real files."""
import unittest

from team_capabilities.camp.buddy_camp_pantry import CampPantry, allowed_transfer
from team_capabilities.survival.buddy_evening import check_plan
from executor.board_contract import validate_plan
from executor.companion_tasks import CompanionTasks
from .test_squad4_handoff_and_evening import make_squad4, sync_household
from .test_warehouse import box


def food(name, n=1):
    return dict(prefab=name,count=n,health_delta=1,hunger_delta=12.5,sanity_delta=0)


class Pantry(unittest.TestCase):
    def setUp(self):
        self.rows = make_squad4()
        self.pantry = CampPantry()
        self.a, self.k, self.w, self.g = [r["observation"] for r in self.rows.values()]
        self.k["buddy"]["prefab"] = "wilson"
        for i,r in enumerate(self.rows.values(), 1):
            o = r["observation"]
            o["buddy"].update(guid=i,inventory=dict(torch=1))
            o["world"]["day"] = 3
            if "storage" not in o["capabilities"]:
                o["capabilities"].append("storage")
        self.g["buddy"]["hunger"] = 52

    def chest(self, o, **supplies):
        o["farm"] = dict(near_home=True,team_storage=True, shared_supplies=True,
                         has_supplies_bin=True, supplies_bin=81, seed_bin=90)
        o["containers"] = [box(90,seeds=9),box(81,**supplies)]
        return o["containers"][1]

    def plan(self, slot, target):
        row = self.rows[slot]
        task = dict(id="pantry",title="营地补给",priority=1,target=target)
        raw = dict(goal=row["interaction"]["goal"],tasks=[task])
        return validate_plan(raw,row)

    def orders(self, now=10, blocked=None, busy=()):
        sync_household(self.rows,now)
        orders = self.pantry.orders(self.rows, now, blocked or {}, busy)
        for s,t in orders.items():
            self.plan(s,t)
        return orders

    def test_day3_miner_and_hungry_guard_each_go_home(self):
        self.a["buddy"]["inventory"].update(goldnugget=3,rocks=15,drumstick=2,smallmeat=2,froglegs=3)
        self.a["buddy"]["position"]["x"] = 115
        self.g["buddy"]["position"]["x"] = 124
        jobs = self.orders()
        self.assertEqual(set(jobs),{"buddy1","buddy4"})
        for t in jobs.values():
            self.assertEqual(t,dict(type="return_home",home_id="home:1"))
        self.a["buddy"]["position"].update(x=2,z=0)
        self.g["buddy"]["position"].update(x=0,z=1)
        give = self.orders()["buddy1"]
        self.assertEqual((give["type"],give["target_buddy_id"],give["count"]),("give_buddy","buddy4",1))
        self.assertIn(give["prefab"],{"drumstick","smallmeat","froglegs"})

    def test_no_rendezvous_outside_camp_even_side_by_side(self):
        for o in [self.a,self.g]:
            o["buddy"]["position"].update(x=22,z=0)
        self.a["buddy"]["inventory"].update(froglegs=2)
        self.assertEqual({t["type"] for t in self.orders().values()},{"return_home"})
        self.g["buddy"]["hunger"] = 135
        self.assertFalse(self.orders())

    def test_distance_buffer_and_no_empty_camp_wait(self):
        self.g["buddy"].update(hunger=88,position=dict(x=280,z=0))
        self.assertFalse(self.orders())
        self.k["buddy"]["inventory"].update(smallmeat=1)
        self.assertEqual(self.orders()["buddy4"]["type"],"return_home")
        self.g["buddy"]["position"]["x"] = 21
        self.assertFalse(self.orders())

    def test_independent_raw_leg_does_not_recall_to_extinct_fire(self):
        self.rows["buddy4"]["_independent_cook"]=True
        self.g["buddy"].update(hunger=37,hunger_max=120,position=dict(x=-18,z=-2))
        self.g["buddy"]["inventory"].update(froglegs=1,cutgrass=16,twigs=1,flint=2)
        self.g["foods"]=[food("froglegs")]
        pit=dict(id="building:42",prefab="campfire",x=3,z=0,status="unconfirmed")
        self.k["places"]["buildings"]=[pit]
        self.assertNotIn("buddy4",self.orders())
        pit["status"]="observed"
        self.k["refueling"]=dict(targets=[dict(building_id=pit["id"],prefab="campfire",lit=True,distance=3)])
        self.assertEqual(self.orders()["buddy4"]["type"],"return_home")

    def test_recheck_cooking_on_actual_fire_and_prioritize_own_food(self):
        self.g["buddy"]["inventory"].update(froglegs=2)
        self.g["foods"] = [food("froglegs",2)]
        self.assertFalse(self.orders())
        self.g["refueling"] = dict(targets=[dict(prefab="firepit",lit=True,distance=2)])
        self.assertEqual(self.orders()["buddy4"],dict(type="eat",prefab="froglegs",count=1))
        self.g["buddy"]["inventory"]["meatballs"] = 1
        self.g["foods"].append(food("meatballs"))
        self.assertEqual(self.orders()["buddy4"]["prefab"],"meatballs")
        self.g["foods"][1]["spoiled"] = True
        self.assertEqual(self.orders()["buddy4"]["prefab"],"froglegs")

    def test_field_pickup_and_no_blind_search(self):
        self.g["nearby"] = [dict(prefab="smallmeat",product="smallmeat",kind="pickup",
                                 guid=101,distance=3,x=3,z=2,can_take=True)]
        self.assertEqual(self.orders()["buddy4"]["pickup_guid"],101)
        self.g["_team_claimed_guids"] = [101]
        self.assertFalse(self.orders())

    def test_chest_roundtrip_storage_and_native_board(self):
        self.a["buddy"]["inventory"].update(froglegs=4)
        self.chest(self.a)
        self.chest(self.g)
        target = self.orders()["buddy1"]
        self.assertEqual(target,dict(type="deposit",container_guid=81,prefab="froglegs",count=4))
        for slot, name in [("buddy1","deposit"),("buddy4","withdraw")]:
            if name=="withdraw":
                self.a["buddy"]["inventory"].pop("froglegs")
                self.chest(self.a, froglegs=4)
                self.chest(self.g, froglegs=4)
                target = self.orders()[slot]
                self.assertEqual(target,dict(type="withdraw",container_guid=81,prefab="froglegs",count=1))
            r = self.rows[slot]
            plan = self.plan(slot,target)
            check_plan(plan,r)
            actor = CompanionTasks()
            actor.adopt(plan,r["observation"])
            self.assertEqual(actor.next_action(r["observation"])[1],name)
        self.g["buddy"]["inventory"]["froglegs"]=1
        self.assertFalse(self.orders())

    def test_keep_two_travel_rations_and_never_claim_seed_bin(self):
        self.k["buddy"]["inventory"].update(carrot=5,seeds=40)
        self.k["foods"] = [food("carrot",5)]
        self.chest(self.k, log=10)
        t = self.orders()["buddy2"]
        self.assertEqual(t,dict(type="deposit",container_guid=81,prefab="carrot",count=3))
        for change in [dict(container_guid=90),dict(count=4),dict(prefab="seeds"),dict(type="withdraw"),
                       dict(count=True),dict(container_guid=124),dict(prefab="monstermeat")]:
            self.assertFalse(allowed_transfer(dict(t,**change),self.rows["buddy2"]))
        self.k["buddy"]["inventory"]["carrot"]=2
        self.chest(self.k, carrot=3)
        self.assertFalse(self.orders())

    def test_box_ambiguity_fullness_and_private_sources(self):
        self.chest(self.g,meatballs=1)
        self.assertEqual(self.orders()["buddy4"]["type"],"withdraw")
        for k,v in [("busy",True),("contents_known",False),("items_complete",False),("distance",12)]:
            self.chest(self.g,meatballs=1)[k]=v
            self.assertFalse(self.orders())
        self.chest(self.g, meatballs=1)["items"][0]["spoiled"]=True
        self.assertFalse(self.orders())
        for k,v in [("near_home",False),("shared_supplies",False),("team_storage",False),("seed_bin",81)]:
            self.chest(self.g,meatballs=1)
            self.g["farm"][k]=v
            self.assertFalse(self.orders())
        self.chest(self.g,berries=15)
        self.assertFalse(self.orders())

    def test_no_double_booking_one_known_box(self):
        self.chest(self.g, meatballs=1, berries=3)
        self.chest(self.k, meatballs=1, berries=3)
        self.k["buddy"]["hunger"]=68
        self.assertEqual(list(self.orders()),["buddy4"])
        self.chest(self.k, meatballs=2)
        self.assertFalse(self.orders())
        self.chest(self.k, meatballs=1,berries=3)
        self.a["action"] = dict(op="deposit",status="running")
        self.assertFalse(self.orders())

    def test_previous_world_not_a_meal(self):
        self.g["buddy"]["position"]["x"]=90
        self.chest(self.k, meatballs=2)
        self.assertEqual(self.orders()["buddy4"]["type"],"return_home")
        for r in self.rows.values():
            r["observation"]["world"]["world_id"]="new"
            r["observation"]["buddy"]["position"]["x"]=110
        self.assertFalse(self.orders(now=12))

    def test_no_repeat_recall_with_same_cargo_when_camp_lacks_box(self):
        self.a["world"]["day"]=4
        self.a["buddy"]["inventory"]["froglegs"]=5
        self.g["buddy"]["hunger"]=146
        self.assertFalse(self.orders())
        self.a["buddy"]["position"]["x"]=18
        self.assertFalse(self.orders(now=12))
        self.a["buddy"]["inventory"]["froglegs"]=6
        self.assertEqual(self.orders(now=20)["buddy1"]["type"], "return_home")

    def test_legacy_box_has_no_authority_for_food(self):
        self.k["buddy"]["inventory"]["carrot"]=8
        self.chest(self.k,log=2)
        del self.k["farm"]["team_storage"]
        self.assertFalse(self.orders())

    def test_camp_arrival_uses_fixed_point_for_out_of_reach_handoff(self):
        self.a["buddy"]["inventory"]["froglegs"]=3
        self.a["buddy"]["position"]["x"]=5
        self.g["buddy"]["position"]["x"]=-4
        actions = self.orders()
        self.assertEqual(set(actions),{"buddy1","buddy4"})
        for action in actions.values():
            self.assertEqual((action["type"],action["x"],action["z"]),("move_to",0,0))

    def test_busy_keeper_can_report_a_verified_chest(self):
        self.rows["buddy2"]["active_task_id"]="chop"
        self.chest(self.k, meatballs=3)
        self.g["buddy"]["position"]["x"]=62
        self.assertEqual(self.orders()["buddy4"]["type"], "return_home")

    def test_guard_returns_for_confirmed_inbound_meat_not_random_work(self):
        self.g["buddy"]["position"]["x"]=90
        self.a["buddy"]["position"]["x"]=100
        self.a["buddy"]["inventory"]["froglegs"]=3
        r = self.rows["buddy1"]
        task = dict(id="recall",status="in_progress",target=dict(type="return_home",home_id="home:1"))
        r.update(active_task_id="recall",current_task_board=dict(tasks=[task]))
        self.assertEqual(self.orders()["buddy4"]["type"],"return_home")
        task["target"] = dict(type="inventory",prefab="twigs",count=40)
        self.assertFalse(self.orders())

    def test_dont_use_stale_guard_chest_as_active_authority(self):
        self.chest(self.g, cookedmeat=1)
        t = self.orders()["buddy4"]
        self.g["farm"]["shared_supplies"]=False
        self.assertFalse(allowed_transfer(t,self.rows["buddy4"]))
        self.assertFalse(self.orders())

    def test_danger_or_reservations_cancel_the_transfer(self):
        self.chest(self.a)
        self.a["buddy"]["inventory"]["froglegs"]=3
        t = self.orders()["buddy1"]
        r = self.rows["buddy1"]
        r["household"]["members"]["buddy1"]["reserved"] = dict(froglegs=2)
        self.assertFalse(allowed_transfer(t,r))
        self.a["escape"]=True
        self.assertFalse(self.orders())

    def test_stale_unsafe_manual_busy_restricted_or_wrong_world(self):
        self.g["buddy"]["position"]["x"]=90
        self.a["buddy"].update(position=dict(x=110,z=0))
        self.a["buddy"]["inventory"]["meat"]=2
        self.assertTrue(self.orders())
        self.assertFalse(self.orders(busy={"buddy1"}))
        self.assertFalse(self.orders(blocked={"buddy1":{"return_home"}}))
        self.a["foods"]=[dict(food("meat"),stale=True)]
        self.assertFalse(self.orders())
        self.a["foods"]=[]
        self.a["escape"]=True
        self.assertFalse(self.orders())
        self.a["escape"]=False
        self.rows["buddy1"]["interaction"]["instruction"]="等等"
        self.assertFalse(self.orders())
        self.a["world"]["world_id"]="other"
        self.assertFalse(self.orders())
