"""Replay early Wigfrid decisions through the real board validator and native task adapter."""
import asyncio
from types import SimpleNamespace
from unittest import TestCase, mock
from unittest.mock import AsyncMock, patch
from team_capabilities.paths import PROJECT_ROOT

from .test_squad4_handoff_and_evening import make_squad4, sync_household, recipe
from team_capabilities.execution.buddy_forage import Forager, first_guard
from team_capabilities.combat.buddy_hunts import route
from executor.board_contract import validate_plan
from executor.companion_tasks import CompanionTasks


class GuardHunter(TestCase):
    def setUp(self):
        self.rows=make_squad4()
        self.row=self.rows["buddy4"]
        self.row.update(version="v1",intent_version=1)
        self.o=o=self.row["observation"]
        self.b=o["buddy"]
        self.b.update(health=200,health_max=200,inventory={"torch":1})
        o["world"].update(day=1,seconds_until_next_phase=220)
        o["places"]["home"]["prefab"]="multiplayer_portal"
        o["capabilities"]+=["eat","move","search","work","combat","equip"]
        o["equipment"]=[dict(prefab="torch",guid=17,usable=True,fuel_percent=.9)]
        o["perception"]["points"]=[dict(x=12,z=2)]
        o["recipes"]={
            "pickaxe":recipe("pickaxe",dict(twigs=2,flint=2)),
            "spear_wathgrithr":recipe("spear_wathgrithr",dict(twigs=2,flint=2,goldnugget=2)),
            "wathgrithrhat":recipe("wathgrithrhat",dict(rocks=2,goldnugget=2))}
        self.bag=self.b["inventory"]
        self.frog=dict(prefab="frog",guid=33,health=100,hostile=True,distance=8,x=8,z=2)
        self.sync()

    def sync(self):
        self.hh=sync_household(self.rows)
        self.hh["hunt_marks"]=[]

    def patch(self):
        patch=Forager("buddy4").patch(self.row,200)
        self.assertIsNotNone(patch)
        validate_plan(patch,self.row)
        return patch["tasks"][0]["target"]

    def test_collect_next_to_blocked_eat_with_night_light_scheduled(self):
        r=self.rows["buddy2"]
        r.update(intent_version=1,version="v1",review_reason="search_or_prerequisite_blocked")
        o=r["observation"]
        o["world"].update(day=3,phase="dusk",seconds_until_next_phase=43)
        o["buddy"].update(inventory={"torch":1,"log":2},hunger=69,hunger_max=150)
        o["capabilities"]+=["eat","collect"]
        o["nearby"]=[dict(product="berries",guid=49,distance=2,x=0,z=2)]
        tasks=[dict(id="night",status="scheduled",target=dict(type="equip",prefab="torch")),
               dict(id="arrive",status="done",target=dict(type="move_to",x=0,z=2)),
               dict(id="eat",status="blocked",target=dict(type="eat",prefab="berries",count=1))]
        r["current_task_board"]=dict(tasks=tasks)
        a=Forager("buddy2")
        patch=a.patch(r,200)
        self.assertEqual(patch["tasks"][0]["target"],dict(type="inventory",prefab="berries",count=1,allow_search=False))
        self.assertFalse(patch["cancel_task_ids"])
        for k,v in [("distance",10),("can_take",False)]:
            o["nearby"][0][k]=v
            self.assertIsNone(a.patch(r,210))
            o["nearby"][0].update(distance=2,can_take=True)
        o["world"]["seconds_until_next_phase"]=6
        self.assertIsNone(a.patch(r,211))

    def test_dusk_hunger_does_not_wait_for_scheduled_torch(self):
        self.row.update(_independent_cook=True,review_reason="only_scheduled_tasks")
        self.b.update(hunger=14,hunger_max=120,health=185,position=dict(x=-369,z=-63))
        self.o["world"].update(day=3,phase="dusk",seconds_until_next_phase=103)
        self.o["places"]["home"].update(x=-422,z=-134)
        self.bag.update(log=3,cutgrass=19)
        self.pick()
        self.o["capabilities"].append("collect")
        self.sync()
        task=dict(id="light",status="scheduled",target=dict(type="equip",prefab="torch"))
        self.row["current_task_board"]=dict(tasks=[task])
        a=Forager("buddy4")
        patch=a.patch(self.row,200)
        self.assertIsNotNone(patch)
        validate_plan(patch,self.row)
        self.assertEqual(patch["tasks"][0]["target"]["type"],"explore")
        self.assertFalse(patch["cancel_task_ids"])
        a.dusk_food_day=3
        self.assertIsNone(a.patch(self.row,201))
        self.o["nearby"]=[dict(prefab="froglegs",product="froglegs",guid=117,kind="pickup",
                                x=-368,z=-63,distance=1,can_take=True)]
        self.assertEqual(a.patch(self.row,205)["tasks"][0]["target"]["pickup_guid"],117)
        self.o["world"]["seconds_until_next_phase"]=7
        self.assertIsNone(a.patch(self.row,209))

    def test_last_daylight_nearby_frog_only(self):
        self.row["_independent_cook"]=True
        self.b.update(hunger=24,hunger_max=120,health=185)
        self.pick()
        self.sync()
        self.o["world"].update(day=3,seconds_until_next_phase=32)
        self.o["enemies"]=[self.frog]
        self.assertEqual(route(self.row,"buddy4",())["target_guid"],33)
        self.o["enemies"]=[]
        self.hh["hunt_marks"]=[dict(kind="pond",x=40,z=2)]
        self.assertIsNone(route(self.row,"buddy4",()))
        self.o["enemies"]=[self.frog]
        self.o["world"].update(phase="dusk",seconds_until_next_phase=12)
        self.assertIsNone(route(self.row,"buddy4",()))

    def test_empty_board_does_not_force_direction_while_planner_waits(self):
        self.row.update(_independent_cook=True)
        self.b.update(hunger=16.7,hunger_max=120,health=198,position=dict(x=-416,z=51.76))
        self.o["places"]["home"].update(x=-422,z=-134)
        self.o["world"].update(day=3,seconds_until_next_phase=40)
        self.bag.update(log=3,cutgrass=22,twigs=12)
        self.pick()
        self.sync()
        f=Forager("buddy4")
        f.search_day=3
        f.search_count=2
        for phase,left in (("day",40),("dusk",140)):
            self.o["world"].update(phase=phase,seconds_until_next_phase=left)
            client=SimpleNamespace(pending=True,local_routines=True,versions={"buddy4":"v1","buddy2":"v1"},
                                   rpc=AsyncMock(return_value=dict(accepted=True)))
            f.search_at=f.cooldown=0
            self.assertFalse(asyncio.run(f.step(client,dict(members=self.rows))))
            client.rpc.assert_not_called()
            self.assertEqual(client.versions,{"buddy4":"v1","buddy2":"v1"})

    @mock.patch.dict("os.environ", DST_BUDDY_CONFIG=str(PROJECT_ROOT / "team_config.example.json"))
    def test_guard_checks_live_pond_and_waits_only_for_imminent_spawn(self):
        from team_capabilities.combat.buddy_hunts import wait_for_frog
        self.row.update(_independent_cook=True)
        self.b.update(hunger=20,hunger_max=120,health=192,position=dict(x=0,z=2))
        self.bag.update(log=2,cutgrass=22,twigs=12)
        self.pick()
        self.sync()
        p=dict(prefab="pond",x=16,z=2,spawning=True,frogs_in=2,frogs_out=0,spawn_seconds=8)
        self.o["perception"]["pois"]=[p]
        self.hh["hunt_marks"]=[dict(kind="pond",x=16,z=2,frog_recheck_days=.02),
                               dict(kind="pond",x=65,z=2),dict(kind="pond",x=73,z=2)]
        self.assertEqual(route(self.row,"buddy4",())["x"],9)
        f=Forager("buddy4")
        self.b["position"]["x"]=9
        client=SimpleNamespace(pending=True,local_routines=True,versions={"buddy4":"v1"},rpc=AsyncMock())
        self.assertFalse(asyncio.run(f.step(client,dict(members=self.rows))))
        self.assertEqual(client.versions,{"buddy4":"v1"})
        self.assertFalse(f.frog_wait)
        client.pending=False
        self.assertTrue(asyncio.run(f.step(client,dict(members=self.rows))))
        client.rpc.assert_not_called()
        self.assertTrue(f.frog_wait)
        windows={}
        def wait(now):return wait_for_frog(self.row,(),now,windows)
        self.assertTrue(wait(10))
        self.assertTrue(wait(17))
        self.assertFalse(wait(20))
        self.assertFalse(wait(21))
        self.o["enemies"]=[dict(self.frog,x=15,distance=6)]
        self.assertFalse(wait(60))
        self.assertEqual(route(self.row,"buddy4",())["target_guid"],33)
        self.o["enemies"]=[]
        for change in (dict(frozen=True),dict(spawning=False),dict(frogs_in=0),
                       dict(spawn_seconds=55),dict(spawn_seconds=None),dict(unsafe=True)):
            self.o["perception"]["pois"]=[dict(p,**change)]
            self.assertFalse(wait(65))
        self.o["perception"]["pois"]=[dict(p,frogs_out=1)]
        self.o["nearby"]=[dict(product="froglegs",guid=65,distance=1,x=8,z=2)]
        self.assertFalse(wait(70))
        self.o["nearby"]=[]
        self.assertTrue(wait(75))
        self.assertFalse(wait(78))

    def test_distant_pond_report_does_not_reverse_cluster_route(self):
        self.row["_independent_cook"]=True
        self.b.update(hunger=15,hunger_max=120,health=192,position=dict(x=-300,z=-145))
        self.o["world"].update(day=3,seconds_until_next_phase=190)
        self.bag.update(log=2,cutgrass=22,twigs=12)
        self.pick()
        self.sync()
        self.hh["hunt_marks"]=[dict(kind="pond",x=-386,z=-51,recent_frogs=True),
                               dict(kind="pond",x=-206,z=-254),dict(kind="pond",x=-210,z=-261)]
        self.assertGreater(self.patch()["x"],-300)
        self.o["enemies"]=[dict(self.frog,x=-308,z=-145)]
        self.assertEqual(self.patch()["target_guid"],33)

    def test_day_three_bank_meal_and_recheck(self):
        self.row["_independent_cook"]=True
        self.b.update(position=dict(x=-426,z=-6),hunger=22,hunger_max=120,health=192)
        self.o["places"]["home"].update(x=-422,z=-134)
        self.o["world"].update(day=3,seconds_until_next_phase=255)
        self.bag.update(log=2,cutgrass=27,twigs=14)
        self.pick()
        north=dict(kind="pond",x=-386,z=-51,age=120,remembered=True)
        group=[dict(north,x=x,z=-254) for x in (-194,-206,-210)]
        self.hh["hunt_marks"]=[north,*group]
        self.assertEqual(self.patch()["type"],"move_to")
        self.b.update(position=dict(x=-382,z=-46),hunger=10)
        north["frog_recheck_days"]=.07
        self.row["current_task_board"]=dict(tasks=[dict(id="wait_frog",status="blocked",
                                                   target=dict(type="attack",prefab="frog",count=1))])
        target=self.patch()
        self.assertGreater(target["x"],-382)
        self.assertLess(target["z"],-46)
        for p in group:p["frog_recheck_days"]=.1
        self.assertIsNone(route(self.row,"buddy4",()))
        self.hh["hunt_marks"]=[dict(kind="frog",x=-400,z=-72,age=1)]
        self.assertLess(route(self.row,"buddy4",())["x"],-382)
        self.o["world"]["frog_rain"]=True
        self.assertIsNone(route(self.row,"buddy4",()))

    def test_restock_before_long_survey_and_continue_past_spent_bank(self):
        self.row.update(_independent_cook=True,_urgent_offers={})
        self.b.update(position=dict(x=-388,z=-46),hunger=65,hunger_max=120,health=192)
        self.o["places"]["home"].update(x=-422,z=-134)
        self.o["world"].update(day=3,seconds_until_next_phase=203)
        self.o["capabilities"]+=["collect","place","craft"]
        self.o["recipes"]["campfire"]=recipe("campfire",dict(log=2,cutgrass=3),placement=True)
        self.bag.update(cutgrass=25,twigs=12,axe=1,flint=1)
        self.o["equipment"].append(dict(prefab="axe",guid=52,usable=True,tools=["CHOP"]))
        self.pick()
        north=dict(kind="pond",x=-386,z=-51,age=120,remembered=True)
        marks=[north,dict(north,x=-335,z=-108),*[dict(north,x=x,z=-254) for x in (-194,-206,-210)]]
        self.hh["hunt_marks"]=marks
        self.assertEqual(self.patch().get("prefab"),"log")
        self.b.update(hunger=41.9)
        self.hh["hunt_marks"].append(dict(kind="frog",x=-335,z=-108,age=1))
        self.assertEqual(self.patch()["type"],"move_to")
        self.bag.update(log=3)
        self.b.update(position=dict(x=-344,z=-97),hunger=35)
        self.sync()
        self.hh["hunt_marks"]=marks[:-1]
        step=self.patch()
        self.assertGreater(step["x"],-344)
        self.assertLess(step["z"],-97)
        self.o["world"]["seconds_until_next_phase"]=77
        self.assertLess(self.patch()["x"],-344)

    def test_staged_route_after_fuel_pickup_at_depleted_pond(self):
        self.row["_independent_cook"]=True
        self.b.update(position=dict(x=-380,z=-46),hunger=29.84,hunger_max=120,health=183,free_slots=2)
        self.o["places"]["home"].update(x=-422,z=-134)
        self.o["world"].update(day=3,seconds_until_next_phase=119)
        self.bag.update(log=3,cutgrass=22,twigs=12,acorn=2,axe=1,berries=1,flint=3,
                        nitre=1,petals=4,pinecone=1,rocks=4)
        self.pick()
        north=dict(kind="pond",x=-386,z=-51,age=120,remembered=True)
        group=[dict(north,x=x,z=-254) for x in (-194,-206,-210)]
        self.hh["hunt_marks"]=[dict(north,frog_recheck_days=.18),*group]
        step=self.patch()
        self.assertEqual(step["type"],"move_to")
        self.assertGreater(step["x"],-380)
        self.assertLess(step["z"],-46)
        self.b["hunger"]=34.0
        self.o["world"]["seconds_until_next_phase"]=141
        self.assertGreater(self.patch()["x"],-380)
        self.b["hunger"]=29.84
        self.o["world"]["seconds_until_next_phase"]=70
        self.assertIsNone(route(self.row,"buddy4",()))

    def test_opening_dusk_reserves_last_twig_before_spare_axe(self):
        self.row["_independent_cook"]=True
        self.b.update(hunger=67,hunger_max=120)
        self.bag.update(cutgrass=1,twigs=1,flint=4,rocks=7,goldnugget=3)
        self.pick()
        self.o["world"].update(phase="dusk",seconds_until_next_phase=70)
        self.o["recipes"]["axe"]=recipe("axe",dict(twigs=1,flint=1))
        self.o["recipes"]["axe"]["ready"]=True
        self.sync()
        self.assertEqual(self.patch(),dict(type="inventory",prefab="twigs",count=2,allow_search=True))
        self.o["world"]["seconds_until_next_phase"]=20
        self.assertIsNone(first_guard(self.row,"buddy4",()))
        self.bag["twigs"]=2
        self.o["recipes"]["spear_wathgrithr"]["ready"]=True
        self.sync()
        self.assertEqual(self.patch()["recipe_id"],"spear_wathgrithr")

    def test_first_day_scout_heads_for_reported_ore_while_short_on_flint(self):
        self.row["_independent_cook"]=True
        self.b.update(hunger=102,hunger_max=120,position=dict(x=200,z=2))
        self.bag.update(twigs=3,cutgrass=1)
        self.o["world"].update(seconds_until_next_phase=105)
        self.sync()
        self.hh["gold_sites"]=[dict(x=240,z=2)]
        self.assertEqual(self.patch(),dict(type="move_to",x=234,z=2))
        self.o["nearby"]=[dict(prefab="flint",kind="pickup",product="flint",guid=88,distance=3,x=203,z=2)]
        self.assertEqual(self.patch()["prefab"],"flint")

    def test_dusk_at_mine_uses_gold_before_lab(self):
        from team_capabilities.camp.buddy_camp_dispatch import CampDispatch
        self.b.update(position=dict(x=127,z=-41),hunger=60.9,hunger_max=120)
        self.bag.update(twigs=4,flint=7,rocks=9,goldnugget=2,smallmeat=1)
        self.pick()
        for row in self.rows.values():
            o=row["observation"]
            o["world"].update(day=1,phase="dusk",seconds_until_next_phase=40)
            o["recipes"]["researchlab"]=recipe("researchlab",dict(log=4,rocks=4,goldnugget=1))
        self.o["recipes"]["spear_wathgrithr"]["ready"]=True
        self.sync()
        camp=CampDispatch()
        camp.plan(self.rows,1,{},cfg={"independent_squad":True})
        self.assertFalse(self.row.get("_lab_hold"))
        target=camp.board("buddy4",self.row)["tasks"][0]["target"]
        self.assertEqual(target["recipe_id"],"spear_wathgrithr")

    def test_distant_old_campfire_does_not_pull_hungry_hunter_home(self):
        self.b.update(hunger=25,hunger_max=120,position=dict(x=105,z=289))
        self.bag.update(froglegs=1,cutgrass=14,flint=2,goldnugget=2)
        self.o["capabilities"] += ["place","craft","collect"]
        self.o["places"]["home"].update(x=192,z=320)
        self.o["places"]["buildings"]=[dict(prefab="campfire",id="building:89",x=192,z=320,status="observed")]
        self.o["foods"]=[dict(prefab="froglegs",count=1,hunger_delta=12.5)]
        self.o["recipes"]["campfire"]=recipe("campfire",dict(log=2,cutgrass=3),placement=True)
        self.o["recipes"]["axe"]=recipe("axe",dict(twigs=1,flint=1))
        self.row["_urgent_offers"]={}
        self.pick()
        self.assertIsNone(route(self.row,"buddy4",()))
        self.assertEqual(self.patch()["prefab"], "twigs")
        self.bag["twigs"]=1
        self.o["recipes"]["axe"]["ready"]=True
        self.sync()
        self.assertEqual(self.patch()["recipe_id"],"axe")
        self.bag.pop("twigs")
        self.bag["axe"]=1
        self.o["equipment"].append(dict(prefab="axe",guid=59,usable=True,tools=["CHOP"]))
        self.sync()
        self.assertEqual(self.patch()["prefab"],"log")
        self.bag["log"]=2
        self.o["recipes"]["campfire"]["ready"]=True
        self.sync()
        fire=self.patch()
        self.assertEqual(fire["prefab"],"campfire")
        self.assertLess(abs(fire["x"]-105),6)

    def test_hungry_hunter_inside_camp_can_fetch_logs_after_fire_expires(self):
        self.b.update(hunger=37,hunger_max=120,position=dict(x=189,z=320))
        self.bag.update(froglegs=1,cutgrass=16,flint=2,twigs=1)
        self.o["capabilities"] += ["place","craft","collect"]
        self.o["places"]["home"].update(x=192,z=320)
        self.o["places"]["buildings"]=[dict(prefab="campfire",id="building:89",x=196,z=320,status="unconfirmed")]
        self.o["foods"]=[dict(prefab="froglegs",count=1,hunger_delta=12.5)]
        self.o["recipes"]["campfire"]=recipe("campfire",dict(log=2,cutgrass=3),placement=True)
        self.o["recipes"]["axe"]=recipe("axe",dict(twigs=1,flint=1))
        self.o["recipes"]["axe"]["ready"]=True
        self.row.update(_urgent_offers={},_independent_cook=True)
        self.pick()
        self.assertEqual(self.patch()["recipe_id"],"axe")
        self.b.update(position=dict(x=174,z=318))
        self.sync()
        self.assertIsNone(route(self.row,"buddy4",()))

    def test_revived_guard_supplies_axe_and_logs_before_hunger(self):
        self.b.update(health=50,hunger=78,hunger_max=120)
        self.bag.update(twigs=1,cutgrass=3)
        self.o["capabilities"]+=["place","craft","collect"]
        self.o["recipes"]["campfire"]=recipe("campfire",dict(log=2,cutgrass=3),placement=True)
        self.o["recipes"]["axe"]=recipe("axe",dict(twigs=1,flint=1))
        self.row.update(_urgent_offers={},_independent_cook=True)
        self.sync()
        self.assertEqual(self.patch()["prefab"],"flint")
        self.bag["flint"]=1
        self.o["recipes"]["axe"]["ready"]=True
        self.sync()
        self.assertEqual(self.patch().get("recipe_id"),"axe",self.patch())
        self.bag.update(axe=1,flint=0,twigs=0)
        self.o["equipment"].append(dict(prefab="axe",guid=52,usable=True,tools=["CHOP"]))
        self.sync()
        self.assertEqual(self.patch()["prefab"],"log")

    def test_revived_guard_can_prepare_pick_then_mine_without_engaging(self):
        self.row["_independent_cook"]=True
        self.b.update(health=50,hunger=45,hunger_max=120)
        self.bag.update(log=2,cutgrass=3,twigs=1,drumstick=1)
        self.sync()
        self.assertEqual(first_guard(self.row,"buddy4",())["prefab"],"flint")
        self.bag.update(flint=2,twigs=2)
        self.o["recipes"]["pickaxe"]["ready"]=True
        self.sync()
        self.assertEqual(first_guard(self.row,"buddy4",()).get("recipe_id"),"pickaxe",first_guard(self.row,"buddy4",()))
        self.pick()
        self.assertEqual(first_guard(self.row,"buddy4",())["prefab"],"goldnugget")
        del self.bag["drumstick"]
        self.sync()
        self.o["enemies"]=[self.frog]
        self.assertIsNone(first_guard(self.row,"buddy4",()))
        self.assertIsNone(route(self.row,"buddy4",()))

    def test_meatless_guard_keeps_local_pick_and_spear_work_at_half_hunger(self):
        self.row["_independent_cook"]=True
        self.o["world"].update(day=4)
        self.b.update(health=50,hunger_max=120)
        self.bag.update(log=2,cutgrass=3,twigs=1)
        self.sync()
        for hunger in (48.9,60):
            self.b["hunger"]=hunger
            self.assertIsNone(first_guard(self.row,"buddy4",()))
        self.b["hunger"]=61
        self.assertTrue(first_guard(self.row,"buddy4",())["allow_search"])
        self.b["hunger"]=48.9
        self.o["nearby"]=[dict(guid=123,kind="pickup",prefab="flint",product="flint",distance=10,x=10,z=2)]
        self.assertEqual(first_guard(self.row,"buddy4",()),dict(type="inventory",prefab="flint",
                                                               count=1,allow_search=False))
        self.o["nearby"]=[]
        self.bag.update(flint=2)
        self.assertIsNone(first_guard(self.row,"buddy4",()))
        self.bag.update(twigs=2)
        self.o["recipes"]["pickaxe"]["ready"]=True
        self.sync()
        self.assertEqual(first_guard(self.row,"buddy4",())["recipe_id"],"pickaxe")
        self.pick()
        self.assertIsNone(first_guard(self.row,"buddy4",()))
        self.bag.update(goldnugget=2)
        self.o["recipes"]["spear_wathgrithr"]["ready"]=True
        self.sync()
        self.assertEqual(first_guard(self.row,"buddy4",())["recipe_id"],"spear_wathgrithr")

    def test_meatless_guard_skips_speculative_axe_at_half_hunger(self):
        from team_capabilities.survival.buddy_ration20 import replenish_fire_kit
        self.b.update(hunger=61,hunger_max=120)
        self.bag.update(twigs=1,cutgrass=3)
        self.o["capabilities"]+=["place","craft","collect"]
        self.o["recipes"]["campfire"]=recipe("campfire",dict(log=2,cutgrass=3),placement=True)
        self.o["recipes"]["axe"]=recipe("axe",dict(twigs=1,flint=1))
        self.sync()
        self.assertEqual(replenish_fire_kit(self.row,())["prefab"],"flint")
        for hunger in (60,44.1,8.4):
            self.b["hunger"]=hunger
            self.assertIsNone(replenish_fire_kit(self.row,()))

    def empty_fire_kit(self):
        self.b.update(hunger=69,hunger_max=120,position=dict(x=40,z=0))
        self.bag.update(twigs=1,cutgrass=25)
        self.o["capabilities"]+=["place","craft","collect"]
        self.o["recipes"]["campfire"]=recipe("campfire",dict(log=2,cutgrass=3),placement=True)
        self.o["recipes"]["axe"]=recipe("axe",dict(twigs=1,flint=1))
        self.row.update(_urgent_offers={},_independent_cook=True)
        self.pick()
        self.kit()

    def test_meatless_hunter_keeps_patrol_and_pond_approach_at_low_hunger(self):
        self.empty_fire_kit()
        # Exercise dispatch independently of the supply helper's own hunger floor.
        with patch("team_capabilities.survival.buddy_ration20.replenish_fire_kit") as supply:
            supply.return_value=dict(type="inventory",prefab="flint",count=1,allow_search=True)
            for hunger in (48,54):
                self.b["hunger"]=hunger
                self.hh["hunt_marks"]=[]
                self.assertEqual(self.patch()["type"],"explore")
                self.hh["hunt_marks"]=[dict(kind="pond",x=90,z=0,age=1)]
                self.assertEqual(self.patch()["type"],"move_to")
            supply.assert_not_called()

    def test_failed_fire_supplies_back_off_once_per_task(self):
        self.empty_fire_kit()
        for status,reason in (("blocked","search_budget_exhausted"),("failed","no_nearby_source_for_cutgrass")):
            with self.subTest(status=status):
                actor=Forager("buddy4")
                task=actor.patch(self.row,200)["tasks"][0]
                self.assertEqual(task["title"],"补野炊材料")
                self.row["current_task_board"]=dict(tasks=[dict(task,status=status,blocked_reason=reason)])
                actor.patch(self.row,201)
                actor.patch(self.row,205)
                self.row["current_task_board"]=dict(tasks=[])
                for now in (206,260):
                    self.assertEqual(actor.patch(self.row,now)["tasks"][0]["title"],"外出找猎场")
                self.assertEqual(actor.patch(self.row,261)["tasks"][0]["title"],"补野炊材料")

    def test_after_first_fire_restock_before_blind_search_but_take_nearby_meat(self):
        self.b.update(hunger=69,hunger_max=120,position=dict(x=-397,z=-462))
        self.bag.update(twigs=1,cutgrass=25)
        self.o["capabilities"]+=["place","craft","collect"]
        self.o["recipes"]["campfire"]=recipe("campfire",dict(log=2,cutgrass=3),placement=True)
        self.o["recipes"]["axe"]=recipe("axe",dict(twigs=1,flint=1))
        self.row.update(_urgent_offers={},_independent_cook=True)
        self.pick()
        actor=Forager("buddy4")
        actor.patch(self.row,190)  # bind the actor before recording the fire
        # A planner-owned fire never went through the local forager's clock.
        self.o["refueling"]=dict(targets=[dict(prefab="campfire",lit=True,distance=3)])
        self.b.update(hunger=67)
        self.assertEqual(actor.patch(self.row,195)["tasks"][0]["target"].get("prefab"),"flint")
        self.o.pop("refueling")
        self.b.update(hunger=65)
        actor.cook_fire_until=370
        def step():
            patch=actor.patch(self.row,200)
            validate_plan(patch,self.row)
            return patch["tasks"][0]["target"]
        self.assertEqual(step().get("prefab"),"flint")
        self.bag["flint"]=1
        self.o["recipes"]["axe"]["ready"]=True
        self.sync()
        self.assertEqual(step().get("recipe_id"),"axe")
        self.bag.update(axe=1,flint=0,twigs=0)
        self.o["equipment"].append(dict(prefab="axe",guid=52,usable=True,tools=["CHOP"]))
        self.sync()
        self.assertEqual(step().get("prefab"),"log")
        self.b.update(hunger=29.5)
        self.o["nearby"]=[dict(guid=501,prefab="froglegs",product="froglegs",kind="pickup",
                               can_take=True,distance=1,x=-396,z=-462)]
        self.assertEqual(step().get("pickup_guid"),501)

    def test_hungry_hunter_can_approach_cold_pit_with_fuel(self):
        from team_capabilities.survival.buddy_ration20 import cooking_step
        self.b.update(hunger=29,position=dict(x=0,z=0))
        self.bag.update(log=1,froglegs=1)
        self.o["capabilities"].append("refuel")
        self.o["foods"]=[dict(prefab="froglegs",count=1,hunger_delta=12.5)]
        self.o["places"]["buildings"]=[dict(prefab="firepit",id="building:89",x=11,z=0,status="observed")]
        self.o["refueling"]=dict(targets=[dict(prefab="firepit",building_id="building:89",distance=11,lit=False)])
        self.sync()
        self.assertEqual(cooking_step(self.row,"buddy4",())["type"],"move_to")
        self.b["position"]["x"]=10
        self.o["places"]["buildings"][0]["arrived"]=True
        self.o["refueling"]["targets"][0]["distance"]=1
        self.assertEqual(cooking_step(self.row,"buddy4",())["type"],"refuel")

    def pick(self):
        self.o["equipment"].append(dict(prefab="pickaxe",usable=True,guid=24,tools=["MINE"],equipped=False))
        self.bag["pickaxe"]=1
        self.sync()

    def kit(self):
        self.o["equipment"]+=[
            dict(prefab="wathgrithrhat",guid=25,slot="head",usable=True,equipped=False,armor=.8),
            dict(prefab="spear_wathgrithr",guid=26,slot="hands",usable=True,equipped=False,damage=42)]
        self.sync()

    def _quarry(self):
        from team_capabilities.camp.goal_queue import GoalQueue
        self.row.update(_independent_cook=True,_urgent_offers={})
        self.b.update(hunger=7,hunger_max=120,position=dict(x=0,z=2))
        self.kit()
        self.hh["hunt_marks"]=[dict(kind="pond",x=-27,z=2,age=0)]
        world=self.o["world"]["world_id"]
        self.row["hunting_regions"]=[dict(world_id=world,kind="Rocky",x=x,z=2) for x in (218,252)]
        queue=GoalQueue()
        def refresh():
            queue.begin(world,self.rows)
            queue.observe(self.rows,SimpleNamespace(overnight={}))
            return self.row["_goal_queue"]["大肉"]
        return refresh

    def test_resume_quarry_after_lighting_until_meat_in_bag(self):
        refresh=self._quarry()
        def sites():return [p["x"] for p in refresh()["未核实岩地"]]
        self.assertEqual(sites(),[218,252])
        light=dict(id="torch",title="个人照明",status="ready",target=dict(type="equip",prefab="torch"))
        self.row["current_task_board"]["tasks"]=[light]
        refresh()
        self.assertIsNone(Forager("buddy4").patch(self.row,200))
        light["status"]="done"
        self.b["hunger"]=0
        self.assertEqual(sites(),[218,252])
        self.b["position"]["x"]=218
        self.assertEqual(sites(),[252])
        self.o["enemies"]=[dict(self.frog,prefab="tallbird",health=800,x=226)]
        refresh()
        self.assertEqual(self.patch()["target_guid"],33)
        self.o["enemies"]=[]
        self.o["nearby"]=[dict(product="meat",prefab="meat",guid=58,kind="pickup",can_take=True,
                               distance=2,x=220,z=2)]
        self.assertEqual(refresh()["大肉在包"],0)
        self.assertEqual(self.patch()["pickup_guid"],58)
        self.bag["meat"]=2
        self.assertEqual(refresh()["大肉在包"],2)

    def test_armed_hunter_after_light_uses_real_camp_and_personal_dispatch(self):
        from . import test_squad_night_charcoal as squad
        self._quarry()
        team=squad.NightCharcoal()
        team.setUp()
        for slot,r in self.rows.items():
            r["observation"].update(host_manager=slot=="buddy2",owner=dict(guid=22))
            r["observation"]["world"].update(phase="day",day=2,seconds_until_next_phase=180)
        team.rows=self.rows
        self.row["current_task_board"]["tasks"]=[
            dict(id="light",title="个人照明",status="done",target=dict(type="equip",prefab="torch"))]
        self.assertNotIn("buddy4",team.plan(100))
        self.row["household"]["hunt_marks"]=[dict(kind="pond",x=-27,z=2,age=0)]
        client=SimpleNamespace(pending=True,camp=team.camp,local_routines=True,versions={"buddy4":"v1"},
                               rpc=AsyncMock(return_value=dict(accepted=True)))
        actor=Forager("buddy4")
        self.assertFalse(asyncio.run(actor.step(client,dict(members=self.rows),restricted=team.limits["buddy4"])))
        client.rpc.assert_not_called()
        self.assertEqual(client.versions,{"buddy4":"v1"})
        self.assertEqual(len(self.row["_goal_queue"]["大肉"]["未核实岩地"]),2)

    def test_quarry_unreachable_leg_released_once_only_for_owned_task(self):
        refresh=self._quarry()
        refresh()
        task=dict(id="0_snack_leg",title="核实猎场",status="blocked",target=dict(type="move_to",x=218,z=2),
                  blocked_reason="distant_move_to_unreachable")
        self.row["current_task_board"]["tasks"]=[task]
        self.row["review_reason"]="search_or_prerequisite_blocked"
        self.assertEqual([p["x"] for p in refresh()["未核实岩地"]],[252])
        actor=Forager("buddy4")
        self.assertIsNone(actor.stalled_batch(self.row,100))
        actor.owned={task["id"]}
        self.assertIsNone(actor.stalled_batch(self.row,101))
        self.assertEqual(actor.stalled_batch(self.row,105),task)
        self.row["current_task_board"]["tasks"]=[]
        self.b["position"]["x"]=252
        self.assertEqual(refresh()["未核实岩地"],[])
        self.o["world"]["day"]+=1
        self.assertEqual([p["x"] for p in refresh()["未核实岩地"]],[218])

    def test_map_hunt_clues_only_current_surveyed_land(self):
        from executor.pond_sites import hunting_regions
        from executor.world_graph import CELL
        world=self.o["world"]["world_id"]
        graph=SimpleNamespace(world_id=world,nodes={},cells={})
        for i,name in enumerate(("GenericRockyNoThreat","BGRocky","Rocky")):
            graph.nodes[name]=dict(room_type=name,cells={(10*i,0),(10*i+1,0),(10*i,1)})
            for p in graph.nodes[name]["cells"]:
                graph.cells[p]=dict(land=p[1]==0,node_id=name)
        hints=hunting_regions(graph,self.o)
        self.assertEqual([(p["kind"],p["x"]) for p in hints],[("Rocky",20*CELL),("BGRocky",10*CELL)])
        self.assertFalse(any("guid" in p for p in hints))
        graph.world_id="other"
        self.assertFalse(hunting_regions(graph,self.o))

    def test_half_fed_guard_can_scout_a_nest_edge_but_prefers_ready_pond(self):
        self.row["_independent_cook"]=True
        self.b.update(hunger=58,hunger_max=120)
        self.bag.update(twigs=3,flint=5)
        self.pick()
        self.hh["hunt_marks"]=[dict(kind="tallbirdnest",x=55,z=2,age=1)]
        t=self.patch()
        self.assertEqual(t["type"],"move_to")
        self.assertEqual(t["x"],37)
        self.hh["hunt_marks"].append(dict(kind="pond",x=-42,z=2,age=1))
        self.assertLess(self.patch()["x"],0)
        self.hh["hunt_marks"][-1]["frog_recheck_days"]=.15
        self.assertEqual(self.patch()["x"],37)
        self.b["hunger"]=18
        self.assertIsNone(first_guard(self.row,"buddy4",()))

    def test_morning_hungry_guard_can_stage_a_distant_pond_approach(self):
        self.row["_independent_cook"]=True
        self.b.update(position=dict(x=-330,z=-214),hunger=45,hunger_max=120)
        self.o["places"]["home"].update(x=-422,z=-134)
        self.bag.update(log=2,cutgrass=25)
        self.pick()
        pond=dict(kind="pond",x=-386,z=-51,age=2)
        self.hh["hunt_marks"]=[pond]
        t=self.patch()
        self.assertEqual(t["type"],"move_to")
        self.assertGreater(t["z"],-214)
        self.assertLessEqual((t["x"]+330)**2+(t["z"]+214)**2,100**2)
        pond["frog_recheck_days"]=.05
        self.assertNotEqual(route(self.row,"buddy4",()),t)
        del pond["frog_recheck_days"]
        self.o["world"]["seconds_until_next_phase"]=85
        self.assertNotEqual(route(self.row,"buddy4",()),t)

    def test_field_meal_to_gold_with_no_logs_and_a_bounded_route(self):
        self.row["_independent_cook"]=True
        self.b.update(hunger=40,hunger_max=120,health=190,position=dict(x=-381.92,z=-51.86))
        self.o["places"]["home"].update(x=-422,z=-134)
        self.o["world"].update(day=3,seconds_until_next_phase=201)
        self.bag.update(flint=2,twigs=12,axe=1,nitre=1,rocks=4,petals=4,pinecone=1,cutgrass=22)
        self.pick()
        self.hh["hunt_marks"]=[dict(kind="pond",x=-410,z=-79,age=120,remembered=True)]
        self.assertIsNone(first_guard(self.row,"buddy4",()))
        self.bag["drumstick"]=1
        self.assertEqual(self.patch().get("prefab"),"goldnugget")
        del self.bag["drumstick"]
        self.b["hunger"]=25
        self.assertIsNone(first_guard(self.row,"buddy4",()))
        self.hh["gold_sites"]=[dict(x=-298,z=-150)]
        self.assertGreater(self.patch()["x"],-381)
        self.b["hunger"]=21
        self.assertGreater(self.patch()["x"],-381)
        self.o["work_targets"]=[dict(guid=4,prefab="rock2",work="MINE",products=["goldnugget"],distance=5)]
        self.assertFalse(first_guard(self.row,"buddy4",())["allow_search"])
        self.o["world"]["israining"]=True
        self.assertIsNone(first_guard(self.row,"buddy4",()))

    def test_day_two_pick_scouts_further_for_gold_before_unconfirmed_pond(self):
        self.row["_independent_cook"]=True
        self.b.update(hunger=44.8,hunger_max=120,position=dict(x=-330,z=-214))
        self.o["places"]["home"].update(x=-422,z=-134)
        self.o["world"].update(day=2,seconds_until_next_phase=230)
        self.bag.update(log=2,cutgrass=30,twigs=3,drumstick=1)
        self.pick()
        self.hh["hunt_marks"]=[dict(kind="pond",x=-210,z=-261,age=120,remembered=True)]
        self.o["enemies"]=[dict(prefab="rabbit",guid=78,x=-319,z=-214,distance=11,health=25,hostile=False)]
        t=self.patch()
        self.assertEqual(t.get("prefab"),"goldnugget")
        self.assertTrue(t["allow_search"])
        self.assertEqual(t["source_prefabs"],["rock2"])
        del self.bag["drumstick"]
        self.sync()
        self.o["enemies"]=[dict(prefab="frog",guid=80,x=-326,z=-214,distance=4,health=100)]
        self.assertEqual(self.patch().get("target_guid"),80)
        self.b.update(hunger=12)
        self.assertIsNone(first_guard(self.row,"buddy4",()))

    def test_avoid_empty_pond_and_rabbit_patrol_but_allow_traps(self):
        from team_capabilities.combat.buddy_hunts import check_hunting_trip
        self.row["interaction"].update(mode="autonomous")
        self.hh["hunt_marks"]=[dict(kind="pond",x=-204,z=-280,frog_recheck_days=.04)]
        def trip(name):
            check_hunting_trip(dict(tasks=[dict(id=name,target=dict(type="move_to",x=-204,z=-284))]),self.row)
        with self.assertRaises(ValueError):trip("pond_last_daylight_05")
        with self.assertRaises(ValueError):trip("rabbit_ground_d2")
        with self.assertRaises(ValueError):trip("d2_dusk_mole_hunt")
        trip("rabbit_trap")
        self.hh["hunt_marks"].append(dict(kind="frog",x=-209,z=-280))
        trip("pond_last_daylight_05")

    def test_single_frog_detour_vs_quarry_and_on_route_prey(self):
        self.b.update(hunger=82, hunger_max=120, position=dict(x=0,z=0))
        self.o["places"]["home"].update(x=0,z=0)
        self.o["world"].update(day=7, seconds_until_next_phase=280)
        self.kit()
        frog = dict(kind="frog", x=96, z=0, age=3)
        self.hh["hunt_marks"] = [frog, dict(kind="tallbirdnest",x=0,z=52,age=5)]
        self.assertGreater(route(self.row, "buddy4", ())["z"], 0)
        # Same prey en route to camp costs much less than a dedicated trip.
        self.o["places"]["home"].update(x=100)
        self.assertGreater(route(self.row, "buddy4", ())["x"], 0)
        self.o["places"]["home"].update(x=0)
        self.hh["hunt_marks"] = [frog]
        self.assertGreater(route(self.row, "buddy4", ())["x"], 0)

    def test_opening_bank_on_home_side_then_verify_frogs_locally(self):
        self.row["_independent_cook"]=True
        self.b.update(position=dict(x=-330,z=-214),hunger=45,hunger_max=120)
        self.o["places"]["home"].update(x=-422,z=-134)
        self.o["world"].update(day=2,seconds_until_next_phase=230)
        self.bag.update(log=2,cutgrass=29,twigs=3)
        self.pick()
        north=dict(kind="pond",x=-386,z=-51,age=120,remembered=True)
        south=dict(kind="pond",x=-210,z=-261,age=120,remembered=True)
        self.hh["hunt_marks"]=[south,north]
        first=self.patch()
        self.assertEqual(first["type"],"move_to")
        self.assertGreater(first["z"],-214)
        south.update(age=2,recent_frogs=True,remembered=False)
        self.assertLess(self.patch()["z"],-214)
        south["frog_recheck_days"]=.1
        self.assertGreater(self.patch()["z"],-214)
        self.b.update(hunger=21)
        self.o["enemies"]=[dict(self.frog,x=-315,z=-214,distance=15)]
        self.assertEqual(self.patch()["type"],"move_to")
        self.b.update(position=dict(x=-322,z=-214))
        self.o["enemies"][0]["distance"]=7
        self.assertEqual(self.patch()["target_guid"],33)

    def test_independent_first_gold_is_available_for_the_spear(self):
        self.row["_independent_cook"]=True
        self.pick()
        self.hh["gold_sites"]=[dict(x=41,z=2)]
        self.assertEqual(self.patch()["type"],"move_to")
        self.bag.update(twigs=3,flint=3,goldnugget=2)
        self.o["recipes"]["spear_wathgrithr"]["ready"]=True
        self.sync()
        self.assertEqual(self.patch()["recipe_id"],"spear_wathgrithr")
        self.bag.update(spear_wathgrithr=1,twigs=1,flint=1,goldnugget=2,rocks=2)
        self.o["recipes"]["wathgrithrhat"]["ready"]=True
        self.sync()
        self.assertEqual(self.patch()["recipe_id"],"wathgrithrhat")
        self.kit()
        self.hh["hunt_marks"]=[dict(kind="tallbird",x=43,z=2,age=2)]
        self.assertEqual(self.patch()["type"],"move_to")
        self.o["enemies"]=[dict(self.frog,prefab="tallbird",health=800)]
        self.assertEqual(self.patch()["target_guid"],33)

    def test_short_on_meat_close_frog_and_visible_bird_before_science(self):
        self.row["_independent_cook"]=True
        self.pick()
        self.o["enemies"]=[dict(self.frog,hostile=False)]
        for frac in (.65,.20):
            self.b["hunger"]=frac*self.b["hunger_max"]
            self.sync()
            self.assertEqual(self.patch()["target_guid"],33)
        self.o["enemies"].append(dict(self.frog,guid=34))
        self.assertEqual(route(self.row,"buddy4",())["target_guid"],33)
        self.kit()
        self.o["enemies"]=[dict(self.frog,prefab="tallbird",health=800)]
        self.assertEqual(self.patch()["target_guid"],33)

    def test_day_two_region_survives_restart_and_beats_pond_even_when_starving(self):
        from executor.pond_sites import gold_regions
        from executor.world_graph import WorldGraph
        world=self.o["world"]["world_id"]
        graph=WorldGraph()
        graph.reset(world)
        graph._add_cell(dict(gx=12,gz=1,land=True,node_id="quarry"))
        graph.nodes["quarry"]["products"].add("goldnugget")
        self.row.update(_independent_cook=True,_urgent_offers={},gold_regions=gold_regions(graph,self.o))
        self.b.update(hunger=0,hunger_max=120)
        self.bag.update(twigs=4,flint=3)
        self.o["world"]["day"]=2
        self.o["recipes"]["pickaxe"]["ready"]=True
        self.sync()
        self.assertEqual(self.patch()["recipe_id"],"pickaxe")
        self.pick()
        self.hh["hunt_marks"]=[dict(kind="pond",x=-30,z=2,age=2)]
        self.assertGreater(self.patch()["x"],0)
        self.o["work_targets"]=[dict(guid=4,prefab="rock2",work="MINE",products=["goldnugget"],distance=5)]
        self.assertFalse(self.patch()["allow_search"])
        self.o["world"]["world_id"]="new"
        self.assertFalse(gold_regions(graph,self.o))

    def test_spear_alone_one_bird_eat_or_take_second_then_go_home(self):
        self.row.update(_independent_cook=True,_urgent_offers={})
        self.b.update(hunger=0,hunger_max=120,health=96)
        self.o["places"]["home"].update(x=-36,z=2)
        self.kit()
        self.o["equipment"]=[g for g in self.o["equipment"] if g["prefab"]!="wathgrithrhat"]
        bird=dict(self.frog,prefab="tallbird",health=800)
        self.o["enemies"]=[bird]
        self.assertEqual(self.patch()["target_guid"],33)
        self.o["enemies"].append(dict(bird,guid=34))
        self.assertIsNone(route(self.row,"buddy4",()))
        self.o["enemies"]=[dict(bird,guid=34)]
        self.bag["meat"]=2
        self.b.update(hunger=75,health=185)
        self.assertEqual(route(self.row,"buddy4",())["target_guid"],34)
        self.bag["meat"]=4
        self.assertEqual(route(self.row,"buddy4",())["type"],"return_home")

    def test_missed_hunt_only_releases_own_stale_target(self):
        actor=Forager("buddy4")
        task=dict(id="0_snack_missed",status="blocked",title="猎取蛙腿",
                  blocked_reason="enemy_not_in_view",target=dict(type="attack",target_guid=40))
        self.row.update(review_reason="search_or_prerequisite_blocked",current_task_board=dict(tasks=[task]))
        self.assertIsNone(actor.stalled_batch(self.row,100))
        actor.owned.add(task["id"])
        self.assertEqual(actor.stalled_batch(self.row,101),task)
        self.row["interaction"]["instruction"]="stay"
        self.assertIsNone(actor.stalled_batch(self.row,102))

    def test_guard_frogs_use_current_health_not_headcount(self):
        self.pick()
        self.b.update(health=180, hunger=55, hunger_max=120)
        self.sync()
        for weapon in ("pickaxe","spear","spear_wathgrithr"):
            self.o["equipment"][-1].update(prefab=weapon)
            for size in (2, 5, 11):
                self.o["enemies"]=[dict(self.frog, guid=40+i) for i in range(size)]
                self.o["enemies"][-1].update(x=3, distance=3)
                self.assertEqual(route(self.row,"buddy4",())["target_guid"],39+size)
        self.o["world"]["frog_rain"]=True
        self.assertIsNone(route(self.row,"buddy4",()))
        self.o["world"]["frog_rain"]=False
        self.o["enemies"][0]["prefab"]="spider"
        self.assertIsNone(route(self.row,"buddy4",()))
        self.o["enemies"][0]["prefab"]="frog"
        self.b["health"]=55
        self.assertIsNone(route(self.row,"buddy4",()))

    def test_empty_to_gold_to_complete_kit(self):
        self.assertEqual(self.patch()["prefab"],"flint")
        self.bag.update(twigs=4,flint=2)
        self.o["recipes"]["pickaxe"]["ready"]=True
        self.sync()
        self.assertEqual(self.patch()["recipe_id"],"pickaxe")
        self.bag.update(twigs=2,flint=0)
        self.pick()
        target=self.patch()
        self.assertEqual((target["prefab"],target["source_prefabs"],target["allow_search"]),("goldnugget",["rock2"],True))
        self.hh["gold_sites"]=[dict(x=41,z=2)]
        self.assertEqual(self.patch(),dict(type="move_to",x=35,z=2))
        self.o["work_targets"]=[dict(guid=111,prefab="rock2",work="MINE",products=["goldnugget"],distance=5,x=5,z=2)]
        self.assertFalse(self.patch()["allow_search"])
        self.bag.update(goldnugget=2,rocks=2,flint=2)
        self.o["recipes"]["wathgrithrhat"]["ready"]=True
        self.o["recipes"]["spear_wathgrithr"]["ready"]=True
        self.sync()
        self.assertEqual(self.patch()["prefab"],"goldnugget")  # science reserve
        self.bag["goldnugget"]=3
        self.sync()
        self.assertEqual(self.patch()["recipe_id"],"spear_wathgrithr")
        self.bag.update(spear_wathgrithr=1,twigs=0,flint=0,goldnugget=1)
        self.sync()
        self.assertEqual(self.patch()["prefab"],"goldnugget")
        self.bag["goldnugget"]=3
        self.sync()
        self.assertEqual(self.patch()["recipe_id"],"wathgrithrhat")

    def test_helmet_waits_for_missing_spear_flint(self):
        self.pick()
        self.bag.update(twigs=4,goldnugget=3,rocks=2)
        self.o["recipes"]["wathgrithrhat"]["ready"]=True
        self.sync()
        self.assertEqual(self.patch()["prefab"],"flint")

    def test_reserve_only_the_last_pick_until_equipped(self):
        from team_capabilities.camp.buddy_supply import needs_guard_pick
        self.pick()
        self.assertTrue(needs_guard_pick(self.o))
        self.bag["pickaxe"]=2
        self.assertFalse(needs_guard_pick(self.o))
        self.bag["pickaxe"]=1
        self.kit()
        self.assertFalse(needs_guard_pick(self.o))

    @mock.patch.dict("os.environ", DST_BUDDY_CONFIG=str(PROJECT_ROOT / "team_config.example.json"))
    def test_retry_hunt_records_origin_even_without_pending_plan(self):
        self.row.update(review_reason="search_or_prerequisite_blocked", _independent_cook=True)
        self.b.update(position=dict(x=1,z=2))
        client=SimpleNamespace(pending=False,rpc=AsyncMock(return_value=dict(accepted=True)))
        actor=Forager("buddy4")
        target=dict(type="move_to",x=12,z=2)
        job=dict(id="0_snack_hunt",title="核实猎场",target=target)
        with patch.object(actor,"patch",return_value=dict(tasks=[job],cancel_task_ids=[])):
            self.assertTrue(asyncio.run(actor.step(client,dict(members=self.rows))))
        client.rpc.assert_awaited_once()
        self.b["position"]["x"]=12
        self.assertEqual([p for _,p in actor.hunt_steps],[target,dict(x=1,z=2)])
        self.assertEqual(actor.owned,{job["id"]})

    @mock.patch.dict("os.environ", DST_BUDDY_CONFIG=str(PROJECT_ROOT / "team_config.example.json"))
    def test_pending_planner_and_restrictions(self):
        client=SimpleNamespace(pending=True,local_routines=True,versions={"buddy4":"v1","buddy2":"v1"},
                               rpc=AsyncMock(return_value=dict(accepted=True)))
        self.assertTrue(asyncio.run(Forager("buddy4").step(client,dict(members=self.rows))))
        t=client.rpc.call_args.kwargs["board"]["assignments"]["buddy4"]["tasks"][0]
        self.assertEqual((t["title"],t["target"]["prefab"]),("护卫备战","flint"))
        self.assertEqual(client.versions,{"buddy2":"v1"})
        self.assertIsNone(first_guard(self.row,"buddy4",{"work"}))
        self.row["interaction"]["instruction"]="wait"
        self.assertIsNone(first_guard(self.row,"buddy4",()))

    def test_frog_approach_uses_native_arrival_then_rescans(self):
        from executor.companion_tasks import evaluate_target
        self.b.update(hunger=9,hunger_max=120,health=192,position=dict(x=0,z=2))
        self.o["world"].update(day=3,seconds_until_next_phase=138)
        self.row["_independent_cook"]=True
        self.bag.update(log=2,cutgrass=25,twigs=12)
        self.pick()
        self.o["enemies"]=[dict(self.frog,x=12,distance=12)]
        step=self.patch()
        self.assertEqual(step["type"],"move_to")
        for error in (1.4,2.5):
            self.b.update(position=dict(x=step["x"]-error,z=2))
            self.o["enemies"][0]["distance"]=12-self.b["position"]["x"]
            self.assertTrue(evaluate_target(step,{"_companion":self.o})[0])
            self.assertEqual(self.patch().get("target_guid"),33)
        self.o["enemies"]=[dict(self.frog,guid=34,x=9,distance=6.5)]
        self.assertEqual(self.patch().get("target_guid"),34)
        self.o["enemies"]=[]
        self.assertIsNone(route(self.row,"buddy4",()))

    def test_blocked_local_bank_approach_can_switch_to_visible_frog(self):
        self.b.update(hunger=9,hunger_max=120,health=192,position=dict(x=0,z=2))
        self.o["world"].update(day=3,seconds_until_next_phase=138)
        self.row["_independent_cook"]=True
        self.bag.update(log=2,cutgrass=25,twigs=12)
        self.pick()
        self.o["enemies"]=[self.frog]
        job=dict(id="0_snack_shore",title="核实猎场",status="blocked",
                 blocked_reason="move_arrival_without_progress",
                 target=dict(type="move_to",x=1,z=2,arrival_radius=1))
        self.row.update(review_reason="search_or_prerequisite_blocked",current_task_board=dict(tasks=[job]))
        self.sync()
        patch=Forager("buddy4").patch(self.row,200)
        self.assertIsNotNone(patch)
        validate_plan(patch,self.row)
        self.assertEqual(patch["cancel_task_ids"],[job["id"]])
        self.assertEqual(patch["tasks"][0]["target"]["target_guid"],33)
        job.update(id="planner_move")
        self.assertIsNone(Forager("buddy4").patch(self.row,200))
        job.update(id="0_snack_shore")
        self.o["world"]["frog_rain"]=True
        self.assertIsNone(Forager("buddy4").patch(self.row,200))

    def test_marks_only_approach_then_equip_and_attack(self):
        self.kit()
        self.hh["hunt_marks"]=[dict(kind="spiderden",age=1,x=-24,z=2),dict(kind="pond",age=2,x=44,z=2)]
        t=self.patch()
        self.assertEqual(t["type"],"move_to")
        self.assertGreater(t["x"],0)
        self.o["enemies"]=[dict(self.frog,x=19,distance=19)]
        self.assertEqual(self.patch()["type"],"move_to")
        self.o["enemies"]=[self.frog]
        self.o["perception"]["hazards"]=[dict(prefab="frog",x=8,z=2)]
        patch=Forager("buddy4").patch(self.row,100)
        self.assertEqual(patch["tasks"][0]["title"],"猎取蛙腿")
        for i in (25,26,None):
            tasks=CompanionTasks()
            tasks.adopt(validate_plan(patch,self.row),self.o)
            op,args=tasks.next_action(self.o)[1:]
            if i:
                self.assertEqual((op,args["item_guid"]),("equip",i))
                next(g for g in self.o["equipment"] if g["guid"]==i)["equipped"]=True
            else:
                self.assertEqual((op,args["target_guid"]),("attack",33))

    def test_quarry_pair_from_fresh_squad_dispatch(self):
        from team_capabilities.execution.buddy_forage import plan_camp_and_pond
        from team_capabilities.camp.buddy_camp_dispatch import CampDispatch
        from .test_winona_opening import WinonaOpening
        f=WinonaOpening()
        f.setUp()
        f.phase(3,"day",235)
        f.rows["buddy4"]["observation"]["buddy"].update(inventory={"torch":1},hunger=22,hunger_max=120)
        row=f.rows["buddy1"]
        o=row["observation"]
        self.pick()
        o.update(sister_ready=True,sister_active=True,sister_summoned=True,
                 enemies=[],equipment=self.o["equipment"],capabilities=self.o["capabilities"])
        o["perception"]["points"]=[dict(x=274,z=2)]
        o["buddy"].update(hunger=100,hunger_max=150,inventory=dict(torch=1,pickaxe=1),
                          position=dict(x=270,z=2),health=150,health_max=150)
        hh=sync_household(f.rows)
        hh["hunt_marks"]=[]
        client=SimpleNamespace(camp=CampDispatch(),offers={},urgent_offers={},
             local_actors={"buddy1":Forager("buddy1")},
             ponds=SimpleNamespace(water=SimpleNamespace(active=False),orders=lambda *a:{}))
        self.assertFalse(row.get("_independent_cook"))
        plan_camp_and_pond(client,f.rows,100,f.limits,set(),cfg=f.cfg)
        self.assertTrue(row.get("_quarry_hunt"))
        self.assertTrue(row.get("_hunt_reserved"))
        self.assertEqual(route(row,"buddy1",())["stop_on_pois"],["tallbirdnest"])
        o["world"]["seconds_until_next_phase"]=95
        self.assertIsNone(route(row,"buddy1",()))

    def test_partner_scouts_bird_before_pond_and_hunter_only_approaches_live_fight(self):
        from team_capabilities.combat.buddy_hunts import quarry_pair
        self.b.update(hunger=22,hunger_max=120,position=dict(x=0,z=2))
        self.pick()
        w=self.rows["buddy1"]
        self.row["_independent_cook"]=w["_independent_cook"]=True
        wo=w["observation"]
        wo.update(sister_ready=True,sister_summoned=True,sister_active=True, enemies=[],
                  equipment=self.o["equipment"],capabilities=self.o["capabilities"])
        wo["buddy"].update(inventory=dict(torch=1,pickaxe=1),health=150,health_max=150,hunger=98,
                           hunger_max=150,position=dict(x=0,z=2))
        wo["world"].update(day=3,seconds_until_next_phase=222)
        self.sync()
        self.hh["hunt_marks"]=[dict(kind="pond",x=-25,z=2,age=1),
                               dict(kind="tallbird",x=48,z=2,age=1)]
        quarry_pair(self.rows)
        self.assertNotIn("_hunt_edge",self.row)
        self.assertGreater(route(w,"buddy1",())["x"],0)
        wo["buddy"]["position"]["x"]=40
        bird=dict(self.frog,prefab="tallbird",health=800,x=48)
        wo["enemies"]=[bird]
        target=route(w,"buddy1",())
        self.assertEqual(target["type"],"attack")
        self.assertEqual(Forager("buddy1").patch(w,200)["tasks"][0]["target"],target)
        w["current_task_board"]=dict(tasks=[dict(target=target,status="in_progress")])
        quarry_pair(self.rows)
        self.assertEqual(route(self.row,"buddy4",())["x"],30)
        wo["enemies"].append(dict(bird,guid=84))
        quarry_pair(self.rows)
        self.assertNotIn("_hunt_edge",self.row)

    def test_bird_report_beats_pond_but_never_attacks_a_group(self):
        from team_capabilities.combat.buddy_hunts import HuntBoard
        self.kit()
        scout=self.rows["buddy3"]["observation"]
        bird=dict(self.frog,prefab="tallbird",x=40)
        scout["enemies"]=[bird]
        scout["perception"]["pois"]=[dict(prefab="pond",x=-23,z=2)]
        board=HuntBoard()
        self.hh["hunt_marks"]=board.update(self.o["world"]["world_id"],self.rows,10)
        self.assertGreater(self.patch()["x"],0)
        scout["enemies"].append(dict(bird,guid=34,x=41))
        self.hh["hunt_marks"]=board.update(self.o["world"]["world_id"],self.rows,12)
        self.assertLess(self.patch()["x"],0)

    def test_bird_close_range_uses_spear_and_hat_even_with_stronger_tools(self):
        self.kit()
        self.o["equipment"].append(dict(prefab="hambat",guid=76,usable=True,slot="hands",damage=58))
        self.o["enemies"]=[dict(self.frog,prefab="tallbird",health=800,distance=19,x=19)]
        self.assertEqual(self.patch()["type"],"move_to")
        self.o["enemies"][0].update(distance=8,x=8)
        self.o["perception"]["hazards"]=[dict(prefab="tallbirdnest",x=9,z=2)]
        patch=Forager("buddy4").patch(self.row,200)
        self.assertEqual(patch["tasks"][0]["title"],"单鸟狩猎")
        for expected in (25,26,None):
            tasks=CompanionTasks()
            tasks.adopt(validate_plan(patch,self.row),self.o)
            op,args=tasks.next_action(self.o)[1:]
            if expected:
                self.assertEqual((op,args["item_guid"]),("equip",expected))
                next(g for g in self.o["equipment"] if g["guid"]==expected)["equipped"]=True
            else:self.assertEqual((op,args["target_guid"]),("attack",33))
        self.o["equipment"]=[g for g in self.o["equipment"] if g["guid"]!=25]
        self.assertIsNone(route(self.row,"buddy4",()))

    def test_second_meat_then_egg_then_home(self):
        self.kit()
        self.o["places"]["home"]["x"]=-40
        self.bag["meat"]=1
        nest=dict(prefab="tallbirdnest",product="tallbirdegg",kind="pick",can_take=True,guid=104,x=6,z=2,distance=6)
        self.o["nearby"]=[nest,dict(nest,prefab="meat",kind="pickup",product="meat",guid=103)]
        self.assertEqual(self.patch(),dict(type="inventory",prefab="meat",count=2,pickup_guid=103,allow_search=False))
        self.bag["meat"]=2
        self.o["nearby"]=[nest]
        patch=Forager("buddy4").patch(self.row,200)
        tasks=CompanionTasks()
        tasks.adopt(validate_plan(patch,self.row),self.o)
        self.assertEqual(tasks.next_action(self.o)[1:],("collect",{"target_guid":104}))
        self.o["nearby"]=[dict(nest,guid=105)]
        self.assertEqual(tasks.next_action(self.o)[1],"needs_replan")
        self.o["nearby"]=[]
        del self.bag["meat"]
        self.bag["tallbirdegg"]=1
        self.assertEqual(self.patch()["type"],"return_home")

    def test_do_not_raid_guarded_nest(self):
        self.kit()
        nest=dict(prefab="tallbirdnest",product="tallbirdegg",kind="pick",can_take=True,guid=104,x=6,z=2,distance=6)
        self.o["nearby"]=[nest]
        self.o["perception"]["hazards"]=[dict(prefab="tallbirdnest",x=6,z=2)]
        self.assertIsNone(route(self.row,"buddy4",()))
        self.o["perception"]["hazards"]=[]
        self.o["enemies"]=[dict(self.frog,prefab="tallbird",health=800,distance=12,x=12)]
        self.assertEqual(self.patch()["type"],"attack")
        self.o["world"]["phase"]="dusk"
        self.o["enemies"]=[]
        self.assertIsNone(route(self.row,"buddy4",()))

    def test_spider_limit_and_mixed_groups(self):
        self.kit()
        for kind in ("frog","spider"):
            self.o["enemies"]=[dict(self.frog,prefab=kind,guid=i) for i in (30,31)]
            self.assertEqual(self.patch()["type"],"attack")
            self.o["enemies"].append(dict(self.frog,prefab=kind))
            if kind=="frog":
                self.assertEqual(self.patch()["type"],"attack")
            else:
                self.assertIsNone(route(self.row,"buddy4",()))
        for other in ("hound","spider","spider_warrior","tallbird"):
            self.o["enemies"]=[self.frog,dict(self.frog,prefab=other,guid=32)]
            self.assertIsNone(route(self.row,"buddy4",()))
        self.o["enemies"]=[self.frog]
        self.assertIsNone(route(self.row,"buddy4",{"attack"}))
        self.b["health"]=85
        self.assertIsNone(route(self.row,"buddy4",()))
        self.b["health"]=180
        self.o["equipment"].pop()
        self.assertIsNone(route(self.row,"buddy4",()))

    def test_never_eat_monster_meat_but_roast_frog_legs(self):
        from team_capabilities.execution.buddy_forage import choose
        self.b.update(hunger=35)
        self.bag["monstermeat"]=1
        self.o["foods"]=[dict(prefab="monstermeat",count=1,hunger_delta=18,health_delta=-20,sanity_delta=-15)]
        self.o["refueling"]=dict(targets=[dict(prefab="firepit",lit=True,distance=2)])
        self.assertIsNone(choose(self.o,[],False))
        self.bag["froglegs"]=1
        self.o["foods"].append(dict(prefab="froglegs",count=1,hunger_delta=12,health_delta=0,sanity_delta=-10))
        self.assertEqual(choose(self.o,[],False),dict(type="eat",prefab="froglegs",count=1))

    def test_loot_and_camp_food_do_not_replace_personal_rations(self):
        self.kit()
        self.hh["stock"]={"meat":20}
        self.o["enemies"]=[self.frog]
        self.assertEqual(self.patch()["type"],"attack")
        self.o["enemies"]=[]
        self.o["nearby"]=[dict(prefab=p,product=p,distance=3,x=3,z=2,kind="pickup",can_take=True,guid=g)
                          for g,p in enumerate(("silk","monstermeat","froglegs"),40)]
        for p in ("froglegs","silk","monstermeat"):
            t=self.patch()
            self.assertEqual(t["prefab"],p)
            self.assertFalse(t["allow_search"])
            self.o["nearby"]=[i for i in self.o["nearby"] if i["guid"]!=t["pickup_guid"]]
