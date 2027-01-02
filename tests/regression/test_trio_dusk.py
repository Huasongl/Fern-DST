"""Day 12. Carrying the last dinner ingredient away to search for torch grass."""
from copy import deepcopy
from unittest import TestCase

from executor.board_contract import validate_plan
from executor.companion_tasks import _outbound_review
from executor.team_runner import supply_route_blocked
from team_capabilities.planning.field_value import personal_options
from team_capabilities.execution.buddy_forage import opening_light
from team_capabilities.food.buddy_kitchen import urgent_supper
from team_capabilities.survival.dusk_camp import dusk_hint, evening_step
from team_capabilities.survival.buddy_light20 import light_step
from .test_trio_supper import dinner


class DuskCamp(TestCase):
    def setUp(self):
        guard = dinner()
        guard["household"]["members"]["buddy2"] = dict(verified=True)
        self.r = deepcopy(guard)
        self.rows = dict(buddy2=self.r, buddy4=guard)
        self.peer = guard["observation"]
        del self.peer["buddy"]["inventory"]["monstermeat"]
        self.o = self.r["observation"]
        self.o["buddy_id"] = "buddy2"
        self.o["buddy"].update(guid=101, prefab="wickerbottom", position=dict(x=1,z=0),
                               inventory=dict(log=7, twigs=2, monstermeat=1),
                               hunger=85, hunger_max=150, health=125, health_max=125)
        self.o["places"]["buildings"].append(dict(id="building:80", prefab="firepit",
                                                   x=-1, z=0, status="observed"))
        self.o["capabilities"] += ["craft","search"]
        self.o["recipes"]["torch"] = dict(supported=True, product="torch", ready=False,
            ingredients=[dict(prefab=k,count=2) for k in ("cutgrass", "twigs")])

    def step(self):
        return evening_step(self.rows, "buddy2", ())

    def second_hunt(self):
        self.o["world"].update(phase="dusk",seconds_until_next_phase=95)
        self.o["buddy"].update(position=dict(x=-420.23,z=-106.1),hunger=25.6,hunger_max=120,
                               inventory={"torch":2},sanity=27)
        self.o["foods"]=[]
        self.o["equipment"]=[dict(prefab="torch",usable=True,fuel_percent=.95)]*2
        self.o["places"]["home"].update(x=-426,z=-94)
        self.o["places"]["buildings"][-1].update(x=-430.33,z=-91.5)
        job=dict(id="hunt_south_spiders",title="复查南边蛛巢",status="blocked",
                 blocked_reason="outbound_route_review",target=dict(type="move_to",x=-352,z=-200))
        job["route_review"]=_outbound_review(job,dict(x=-416,z=-108),self.o)
        self.r["current_task_board"]=dict(tasks=[job])
        return job

    def test_torches_do_not_pay_for_a_second_food_trip(self):
        job=self.second_hunt()
        for role in ("wathgrithr","wickerbottom","wendy","wilson"):
            with self.subTest(role=role):
                self.o["buddy"]["prefab"]=role
                info=personal_options(self.r,"buddy2")
                review=info["恢复远行前复核"][0]
                self.assertGreater(review["比直返多耗饱食"],12.5)
                self.assertLess(review["入夜前余秒"],0)
                self.assertTrue(job["route_review"]["late"])
                self.assertFalse(job["route_review"]["short_food"])
                self.assertIn("黄昏再出发",info)
                result=self.step()
                self.assertEqual(result["cancel_task_ids"],[job["id"]])
                self.assertEqual(validate_plan(result,self.r)["tasks"][0]["target"],
                                 dict(type="visit_building",building_id="building:80"))

    def test_viable_outing_and_unrelated_work_remain_choices(self):
        job=self.second_hunt()
        self.o["world"]["seconds_until_next_phase"]=160
        b=self.o["buddy"]
        self.assertIsNone(_outbound_review(job,{},self.o))
        b["hunger"]=24
        self.assertTrue(_outbound_review(job,{},self.o)["tight"])
        b["inventory"]["meatballs"]=1
        self.o["foods"]=[dict(prefab="meatballs",count=1,hunger_delta=62.5,health_delta=3,sanity_delta=5)]
        self.assertIsNone(_outbound_review(job,{},self.o))
        self.assertIsNone(self.step())
        self.o["foods"][0]["freshness"]="stale"
        self.assertTrue(_outbound_review(job,{},self.o)["tight"])
        job["blocked_reason"]="repeated_enemy_targeting"
        self.assertIsNotNone(self.step())
        for key in ("at","start_at","deadline","depends_on","team_depends_on","depends_on_team"):
            job[key]=["other"]
            self.assertIsNone(self.step())
            del job[key]
        self.r["interaction"]["instruction"]="等我"
        self.assertIsNone(self.step())
        del self.r["interaction"]["instruction"]
        self.o["escape"]=True
        self.assertIsNone(self.step())
        del self.o["escape"]
        self.assertIsNone(evening_step(self.rows,"buddy2",["visit_building"]))
        self.r["current_task_board"]["tasks"].append(dict(id="urgent",status="ready",target=dict(type="eat")))
        self.assertIsNone(self.step())
        self.r["current_task_board"]["tasks"].pop()
        job["target"].update(x=-429,z=-92)
        self.assertIsNone(self.step())
        self.assertIsNone(_outbound_review(job,{},self.o,encounters=5))

    def test_pursuit_count_survives_empty_waypoints_but_not_collection_or_expiry(self):
        job=self.second_hunt()
        control=self.r["interaction"]
        def run(phase, gap=5, between="search_leg_arrived", instruction=""):
            record={}
            self.o["world"]["phase"]=phase
            rows=[(0,"interrupted","enemy_targeting"),(2,"completed",between),
                  (gap,"failed","enemy_targeting"),(gap+3,"completed","search_leg_arrived"),
                  (gap+6,"interrupted","enemy_targeting")]
            return [supply_route_blocked(dict(control,instruction=instruction),self.o,job,record,
                    dict(status=status,reason=why),at,routing=True) for at,status,why in rows]
        self.assertEqual(run("day"),[False,False,False,False,True])
        self.assertTrue(run("dusk")[2])
        self.assertFalse(run("dusk",gap=50)[2])
        self.assertFalse(run("dusk",between="inventory_increased")[2])
        self.assertFalse(any(run("dusk",instruction="等我")))

    def test_return_instead_of_blocked_search(self):
        self.o["buddy"]["position"]["x"] = 67
        self.o["world"]["seconds_until_next_phase"] = 37
        self.o["refueling"]["targets"] = []
        task = dict(id="0_snack_123", status="blocked", blocked_reason="outbound_route_review",
                    target=dict(type="inventory", prefab="cutgrass", count=2, allow_search=True))
        self.r["current_task_board"] = dict(tasks=[task])
        self.assertLess(min(v for v in dusk_hint(self.r).values() if isinstance(v,(int,float))), 0)
        board = self.step()
        self.assertEqual(board["cancel_task_ids"], [task["id"]])
        self.assertEqual(validate_plan(board, self.r)["tasks"][0]["target"],
                         dict(type="visit_building", building_id="building:80"))
        task["id"] = "assigned"
        self.assertIsNone(self.step())
        task["id"] = "0_snack_123"
        self.r["interaction"]["instruction"] = "hold"
        self.assertIsNone(self.step())
        self.r["interaction"].clear()
        self.o["equipment"] = [dict(prefab="torch", usable=True, fuel_percent=.95)]
        self.assertIsNone(dusk_hint(self.r))

    def test_camp_craft_without_blind_search(self):
        self.o["world"]["seconds_until_next_phase"] = 85
        self.assertIsNone(opening_light(self.r, []))
        self.assertIsNone(light_step(self.r, "buddy2", ()))
        self.o["buddy"]["inventory"]["cutgrass"] = 2
        self.o["recipes"]["torch"]["ready"] = True
        self.assertEqual(self.step()["tasks"][0]["target"]["prefab"], "torch")

    def test_deliver_only_missing_ingredient_then_cook_on_confirmation(self):
        board = self.step()
        self.assertEqual(validate_plan(board, self.r)["tasks"][0]["target"],
                         dict(type="give_buddy", target_buddy_id="buddy4", prefab="monstermeat", count=1))
        self.assertIsNone(urgent_supper(self.rows["buddy4"],"buddy4",()))
        self.peer["buddy"]["inventory"]["monstermeat"] = 1
        self.assertIsNone(self.step())
        meal = urgent_supper(self.rows["buddy4"],"buddy4",())
        self.assertEqual([t["target"]["type"] for t in meal["tasks"]], ["cook_meal", "eat"])

    def test_preserve_unavailable_or_unsafe_stock(self):
        own = self.r["household"]["members"]["buddy2"]
        for data, key, value in (
            (own, "reserved", {"monstermeat":1}), (own, "keep", {"monstermeat":1}),
            (self.o["foods"][0], "freshness", "spoiled"),
            (self.peer["buddy"], "free_slots", 0), (self.peer["buddy"]["position"], "x", 17),
            (self.peer["refueling"]["targets"][0], "lit", False),
            (self.peer["camp_work"], "meals", []), (self.rows["buddy4"], "_claimed_pots", ["building:70"]),
            (self.peer, "enemies", [dict(prefab="hound", hostile=True, distance=1)]),
            (self.r, "active_task_id", "refuel")):
            with self.subTest(key=key):
                original = data.copy()
                data[key] = value
                self.assertIsNone(self.step())
                data.clear()
                data.update(original)
        target = self.step()["tasks"][0]["target"]
        self.r["current_task_board"] = dict(tasks=[dict(target=target, status="failed")])
        self.assertIsNone(self.step())
