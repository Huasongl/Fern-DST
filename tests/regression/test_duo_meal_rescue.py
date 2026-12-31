"""Same-map food failures. All actions use the public native interface."""
from unittest import TestCase

from executor.team_runner import field_meal
from team_capabilities.planning.solo_build import expedition_facts, serving_facts


def row(name, x, hunger):
    return dict(observation=dict(
        bound=True, is_self=False, can_roast_acorn=True,
        world=dict(world_id="farm", phase="day", seconds_until_next_phase=75),
        buddy=dict(prefab=name, position=dict(x=x,z=0), inventory={}, free_slots=2,
                   hunger=hunger, hunger_max=150, health=100, health_max=125),
        capabilities=["eat", "move", "place", "collect", "give_buddy"]),
        interaction=dict(mode="autonomous"))


def berries(n=1, **kw):
    return dict(prefab="berries", count=n, health_delta=0, sanity_delta=0, hunger_delta=9.375, **kw)


class MealRescue(TestCase):
    def setUp(self):
        self.rows = dict(a=row("wickerbottom",0,5), b=row("wendy",2,100))
        self.o = self.rows["a"]["observation"]
        self.b = self.o["buddy"]
        self.b.update(inventory=dict(acorn=2,log=3),health=14)
        self.donor = self.rows["b"]["observation"]
        self.donor["buddy"]["inventory"] = dict(berries=2)
        self.donor["foods"] = [berries(2)]
        self.hh = dict(members=dict(a=dict(verified=True),
                                    b=dict(verified=True,available=dict(berries=1))))
        self.pit = dict(prefab="campfire", distance=6, x=6, z=0, lit=True)

    def meal(self, *tasks, **kwargs):
        return field_meal(self.o, tasks, 100, None, 0, has_teammates=True, **kwargs)

    def facts(self):
        return expedition_facts(self.rows, self.hh)["a"]

    def test_raw_nuts_need_actual_fire_or_verified_recipe(self):
        self.assertIsNone(self.meal())
        self.assertEqual(self.facts()["可补饱食"],0)
        self.assertEqual(self.facts()["烤食条件"]["营火可造"],False)
        self.o["recipes"] = dict(campfire=dict(supported=True, placement=True, ready=True))
        self.assertEqual(self.meal()[0],"place")
        self.o["refueling"] = dict(targets=[self.pit])
        self.assertEqual(self.meal(),("move",dict(x=6,z=0)))
        self.pit["distance"]=2
        self.b["hunger"]=42
        self.assertTrue(self.meal()[1]["roast_nearby"])
        self.assertEqual(self.meal()[1]["prefab"],"acorn")
        self.assertIsNone(self.meal(dict(status="ready",target=dict(type="give_buddy",prefab="acorn"))))
        self.o["can_roast_acorn"]=False
        self.assertIsNone(self.meal())

    def test_distant_fire_not_a_meal_and_no_dark_or_hazard_detour(self):
        self.o["refueling"]=dict(targets=[self.pit])
        self.pit.update(distance=38.5,x=38.5)
        self.assertIsNone(self.meal())
        self.o["recipes"] = dict(campfire=dict(supported=True, placement=True, ready=True))
        self.assertEqual(self.meal()[0],"place")
        self.pit.update(distance=6,x=6)
        self.o["world"]["phase"]="night"
        self.assertIsNone(self.meal())
        self.o["world"]["phase"]="day"
        self.o["perception"]=dict(hazards=[dict(kind="hostile")])
        self.assertIsNone(self.meal())

    def test_no_detour_into_danger_or_for_claimed_or_private_food(self):
        fruit = dict(guid=20, product="berries", kind="pick", can_take=True, distance=3, x=3, z=0)
        for changes in (dict(private=True),dict(reserved=True),dict(can_take=False),
                        dict(x=14),dict(freshness="spoiled"),dict(container_guid=11)):
            self.o["nearby"]=[dict(fruit,**changes)]
            self.assertIsNone(self.meal(),changes)
        self.o["nearby"]=[fruit]
        self.b["prefab"]="wathgrithr"
        self.assertIsNone(self.meal())
        self.b["prefab"]="wendy"
        self.o["world"]["phase"]="night"
        self.assertIsNone(self.meal())
        self.o["world"]["phase"]="day"
        self.o["action"]=dict(status="running")
        self.assertIsNone(self.meal())

    def test_urgent_pick_then_eat_instead_of_waiting_for_unavailable_fruit(self):
        wait=dict(status="ready",target=dict(type="receive_item",prefab="acorn"))
        fruit=dict(guid=444,product="carrot",prefab="carrot_planted",kind="pick",can_take=True,distance=3,x=3,z=0)
        self.o["nearby"]=[fruit]
        self.assertEqual(self.meal(wait),("collect",dict(target_guid=444)))
        self.assertIsNone(self.meal(wait,skip=(444,)))
        self.o["_team_claimed_guids"]=[444]
        self.assertIsNone(self.meal(wait))
        self.b["inventory"]["berries"]=1
        self.o["foods"]=[berries()]
        self.assertEqual(self.meal(dict(status="ready",target=dict(type="eat",prefab="acorn")))[1]["prefab"],"berries")
        self.o["escape"]=True
        self.assertIsNone(self.meal(wait))

    def test_handoff_must_be_local_verified_available_and_uncommitted(self):
        self.assertEqual(self.facts()["近身即食候选"]["b"],dict(berries=1))
        self.assertEqual(self.facts()["未分配即食"],{})
        self.donor["buddy"]["hunger"]=10
        self.assertNotIn("近身即食候选",self.facts())
        self.donor["buddy"]["hunger"]=100
        self.hh["transfers"]=[dict(sender="b",recipient="a")]
        self.assertNotIn("近身即食候选",self.facts())
        self.hh["transfers"]=[]
        self.donor["buddy"]["position"]["x"]=212
        self.assertNotIn("近身即食候选",self.facts())
        self.donor["buddy"]["position"]["x"]=2
        self.donor["world"]["world_id"]="other"
        self.assertNotIn("近身即食候选",self.facts())
        self.donor["world"]["world_id"]="farm"
        self.rows["b"]["current_task_board"]=dict(tasks=[dict(status="ready",
                target=dict(type="give_buddy",prefab="berries",count=2))])
        self.assertNotIn("近身即食候选",self.facts())
        self.rows["b"].pop("current_task_board")
        self.hh["members"]["b"]["verified"]=False
        self.assertNotIn("近身即食候选",self.facts())

    def test_failed_chop_does_not_silence_diner_review(self):
        from team_capabilities.planning.food_handoff import review_meal_waits
        receive = dict(id="roast",status="blocked",blocked_reason="dependencies: b:gift",
                       target=dict(type="eat",prefab="acorn"))
        send = dict(id="gift",status="blocked",blocked_reason="dependencies: chop",
                    target=dict(type="give_buddy",target_buddy_id="a",prefab="acorn"))
        diner = self.rows["a"]
        self.b["inventory"].pop("acorn")
        diner.update(ready=True,review_reason="idle",current_task_board=dict(tasks=[receive]))
        self.rows["b"].update(ready=True,current_task_board=dict(tasks=[send]))
        review_meal_waits(self.rows)
        self.assertEqual(diner.pop("review_reason"),"search_or_prerequisite_blocked")
        self.assertEqual(receive["status"],"blocked")
        send.update(status="ready")
        self.donor["buddy"]["inventory"]["acorn"]=1
        review_meal_waits(self.rows)
        self.assertNotIn("review_reason",diner)
        self.donor["buddy"]["position"]["x"]=212
        review_meal_waits(self.rows)
        self.assertEqual(diner.pop("review_reason"),"search_or_prerequisite_blocked")
        diner["interaction"]["instruction"]="wait"
        review_meal_waits(self.rows)
        self.assertNotIn("review_reason",diner)
        diner["interaction"].clear()
        diner["interaction"]["mode"]="autonomous"
        diner["review_reason"]="return_at_risk"
        review_meal_waits(self.rows)
        self.assertEqual(diner["review_reason"],"return_at_risk")

    def test_reserve_excludes_raw_seeds_and_bad_stacks(self):
        self.b["inventory"].update(berries=4,seeds=2)
        self.o["foods"]=[berries(1,guid=7),berries(1,guid=7),berries(1,stale=True),
                         berries(1,container_guid=2),dict(berries(2),prefab="acorn"),
                         dict(berries(2),prefab="seeds")]
        self.assertEqual(self.facts()["未分配即食"],dict(berries=1))
        self.assertGreater(self.facts()["备餐估算"]["缺口"],0)
        self.o["foods"]=[dict(berries(2),prefab="meatballs",hunger_delta=62.5)]
        self.b["inventory"]["meatballs"]=2
        self.assertEqual(self.facts()["备餐估算"]["缺口"],0)
        self.assertGreater(serving_facts(self.o,[dict(status="ready",target=dict(
            type="give_buddy",prefab="meatballs",count=1))])["备餐估算"]["缺口"],0)
