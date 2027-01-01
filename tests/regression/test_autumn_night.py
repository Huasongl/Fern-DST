"""Replay the solo overnight shelter, with full-light and interrupted variants."""
import unittest

from common.gather_chain import autumn_night_mobile
from executor.companion_tasks import CompanionTasks
from executor.team_runner import night_pickup, trail_staples


class AutumnNight(unittest.TestCase):
    def setUp(self):
        self.torch = dict(prefab="torch", equipped=True, usable=True, fuel_percent=.96)
        self.b = dict(health=150, health_max=150, sanity=200, sanity_max=200,
                      hunger=93, hunger_max=150, position=dict(x=0, z=0),
                      free_slots=4, inventory=dict(torch=1, twigs=2))
        self.o = dict(bound=True, buddy=self.b, equipment=[self.torch], capabilities=["collect"],
                      world=dict(phase="night", day=15, season="autumn", seconds_until_next_phase=55),
                      nearby=[dict(guid=1, product="cutgrass", x=2, z=0, kind="pick", can_take=True),
                              dict(guid=2, product="meat", x=1, z=0, kind="pickup", can_take=True)])
        self.route = dict(id="mine", status="in_progress", target=dict(type="inventory", prefab="rocks"))
        self.shelter = dict(tasks=[dict(id="shelter", status="in_progress",
                                      target=dict(type="stay_home"), end_at=dict(phase="day"))],
                            residence_constraint=dict(x=0,z=0,radius=6,holding=True,task_ids=["shelter"]))

    def test_idle_or_between_legs_one_at_a_time(self):
        for day in (1, 4, 15, 20):
            self.o["world"]["day"] = day
            self.assertEqual(night_pickup(self.o, {}), {"target_guid":1})
            self.assertEqual(night_pickup(self.o, {}, {1}), {"target_guid":2})
            self.assertEqual(trail_staples(self.o, [self.route], "mine"), {"target_guid":1})
            self.assertIsNone(night_pickup(self.o, dict(tasks=[self.route])))
        self.o["world"]["season"] = "winter"
        self.assertIsNone(night_pickup(self.o, {}))
        self.assertIsNone(trail_staples(self.o, [self.route], "mine"))

    def test_night_errands_can_fit_before_a_dawn_job(self):
        order = dict(self.route, status="scheduled", start_at=dict(day=16, phase="day"))
        board = dict(tasks=[order])
        for product, kind in (("seeds","pickup"), ("berries","pick"), ("berries_juicy","pick"), ("carrot","pick")):
            self.o["nearby"] = [dict(guid=3, product=product, kind=kind, x=2, z=0, can_take=True)]
            self.assertEqual(night_pickup(self.o, board), dict(target_guid=3))
        for change in (dict(status="ready"), dict(target=dict(type="stay")),
                       dict(target=dict(type="return_owner")), dict(start_at={})):
            self.assertIsNone(night_pickup(self.o, dict(tasks=[dict(order, **change)])))
        self.o["world"]["seconds_until_next_phase"] = 10
        self.assertIsNone(night_pickup(self.o, board))
        self.assertEqual(order["status"], "scheduled")

    def test_only_verified_hearth_allows_safe_nearby_pickup(self):
        self.b.update(taking_fire_damage=False, overheating=False)
        hazard = dict(kind="fire",guid=33,prefab="campfire",x=0,z=1)
        self.o.update(perception=dict(hazards=[hazard]),
                      refueling=dict(available=True,targets=[dict(hazard,lit=True)]))
        self.assertEqual(night_pickup(self.o, {}), dict(target_guid=2))
        self.o["nearby"][1]["set_aside"]=True
        self.assertIsNone(night_pickup(self.o, {}))
        self.o["nearby"][1]["set_aside"]=False
        hazard["guid"]=34
        self.assertIsNone(night_pickup(self.o, {}))
        self.assertFalse(autumn_night_mobile(self.o))

    def test_statue_only_on_a_clear_full_moon(self):
        self.b["in_light"]=True
        self.o.update(equipment=[],nearby=[dict(prefab="statueglommer",product="glommerflower",
            kind="pick",guid=14,can_take=True,x=1,z=1)])
        self.assertIsNone(night_pickup(self.o,{}))
        self.o["world"]["isfullmoon"]=True
        self.assertEqual(night_pickup(self.o,{}),dict(target_guid=14))
        self.o["enemies"]=[dict(hostile=True,prefab="werepig")]
        self.assertIsNone(night_pickup(self.o,{}))

    def test_shelter_is_bounded_and_player_stays_untouched(self):
        self.assertEqual(night_pickup(self.o, self.shelter), {"target_guid":1})
        self.shelter["residence_constraint"]["x"] = -4
        self.assertIsNone(night_pickup(self.o, self.shelter))
        self.shelter["residence_constraint"]["x"] = 0
        self.shelter["tasks"][0].pop("end_at")
        self.assertIsNone(night_pickup(self.o, self.shelter))
        self.assertIsNone(night_pickup(self.o, dict(tasks=[dict(status="ready",target=dict(type="stay"))])))

    def test_recheck_fuel_and_risk(self):
        for fuel in (None, .12, .55):
            self.torch["fuel_percent"] = fuel
            self.assertFalse(autumn_night_mobile(self.o))
        self.o["world"]["seconds_until_next_phase"] = 22
        self.assertTrue(autumn_night_mobile(self.o))
        self.torch["equipped"] = False
        self.assertFalse(autumn_night_mobile(self.o))
        self.torch["equipped"] = True
        for changes in (dict(escape=True), dict(guarding=True), dict(enemies=[dict(targeting_buddy=True)]),
                        dict(perception=dict(hazards=[dict(kind="fire")])),
                        dict(world=dict(self.o["world"], israining=True)),
                        dict(buddy=dict(self.b,health=40)), dict(buddy=dict(self.b,hunger=15)),
                        dict(buddy=dict(self.b,freezing=True)), dict(buddy=dict(self.b,free_slots=0))):
            obs = dict(self.o, **changes)
            self.assertIsNone(night_pickup(obs, {}))
            self.assertIsNone(trail_staples(obs, [self.route], "mine"))

    def test_skip_other_peoples_items_and_full_stacks(self):
        self.o["nearby"][1]["reserved"] = True
        self.b["inventory"]["cutgrass"] = 40
        self.assertIsNone(night_pickup(self.o, {}))
        self.o["nearby"][1].pop("reserved")
        self.o["_team_claimed_guids"] = [2]
        self.assertIsNone(night_pickup(self.o, {}))

    def test_tool_requires_light_at_actor_and_target(self):
        self.o["refueling"] = dict(targets=[dict(prefab="firepit",lit=True,x=1,z=0,distance=1)])
        self.assertFalse(CompanionTasks._hand_light_protected(self.o, dict(x=3,z=0)))
        self.assertTrue(CompanionTasks._hand_light_protected(self.o, dict(x=7,z=0)))
        self.assertTrue(CompanionTasks._hand_light_protected(self.o, {}))
