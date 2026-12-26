"""Replay early Wigfrid decisions through the real board validator and native task adapter."""
import asyncio
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock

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

    def test_short_on_meat_close_frog_before_science_but_no_desperate_raid(self):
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
        self.assertIsNone(route(self.row,"buddy4",()))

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
