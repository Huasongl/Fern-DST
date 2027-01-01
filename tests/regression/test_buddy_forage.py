"""Run using the installed Fern-DST executor and only synthetic telemetry."""

from pathlib import Path
import sys, asyncio, unittest, tempfile
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[2]
from team_capabilities.execution import buddy_forage as f
from test_companion_search import observation
from executor.board_contract import validate_plan
from executor.companion_tasks import CompanionTasks


def snapshot():
    o = observation()
    o["capabilities"].extend(["eat", "hunger"])
    o["buddy"].update(hunger=70, hunger_max=150)
    o["world"] = dict(day=2, phase="day", seconds_until_next_phase=175, time=0.16)
    r = dict(
        observation=o,
        interaction=dict(mode="autonomous", enabled=True),
        version="abc",
        intent_version="ijk",
        ready=True,
    )
    return {"members": {"buddy1": r}, "interaction": {"goal": "survive"}}


def found(o):
    o["nearby"] = [
        dict(
            guid=81,
            product="carrot",
            kind="pick",
            prefab="carrot_planted",
            distance=3,
            x=0,
            z=3,
        )
    ]
    o["version"] += 1


def food(name="carrot", delta=12.5):
    return dict(
        guid=120,
        prefab=name,
        hunger_delta=delta,
        sanity_delta=0,
        health_delta=1,
        count=1,
    )


class CampBulkTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from .test_squad4_handoff_and_evening import make_squad4
        self.rows = make_squad4()
        self.row = self.rows["buddy1"]
        self.row["_independent_cook"] = True
        self.b = self.row["observation"]["buddy"]
        self.b["inventory"] = dict(torch=1, rocks=11, twigs=26)
        self.guard = self.rows["buddy4"]["observation"]["buddy"]
        self.actor = f.Forager("buddy1")
        self.client = SimpleNamespace(camp=SimpleNamespace(views=self.rows))

    def sync(self):
        from .test_squad4_handoff_and_evening import sync_household
        return sync_household(self.rows)

    async def offered(self):
        with patch.object(self.actor.gather,"offer",return_value=None) as offer:
            await self.actor.bulk_step(self.client,self.row,100,())
            return offer.called

    async def test_project_load_or_shortage_precedes_new_bulk_work(self):
        self.guard["inventory"] = dict(rocks=21)
        self.sync()
        self.assertFalse(await self.offered())
        self.b["inventory"]["rocks"] = 3
        self.sync()
        self.assertTrue(await self.offered())
        self.guard["inventory"].clear()
        self.sync()
        self.assertFalse(await self.offered())
        self.row["_independent_cook"] = False
        self.assertTrue(await self.offered())

    async def test_camp_meat_stays_for_verified_hungry_guard(self):
        self.guard.update(hunger=8.4,hunger_max=120)
        self.b["inventory"] = dict(torch=1,drumstick=2,froglegs=1)
        hh = self.sync()
        hh["buildings"] = ["cookpot","firepit"]
        self.assertFalse(await self.offered())
        self.b["position"]["x"] = 7.1
        self.assertTrue(await self.offered())
        self.b["position"]["x"] = 7
        self.b["inventory"] = dict(torch=1,cookedmeat=1)
        self.client.camp.views = {}
        self.assertFalse(await self.offered())
        hh["members"]["buddy4"]["verified"] = False
        self.assertTrue(await self.offered())


class Tests(unittest.TestCase):
    def setUp(self):
        self.s = snapshot()
        self.r = self.s["members"]["buddy1"]
        self.o = self.r["observation"]
        self.f = f.Forager()
        self.client = SimpleNamespace(
            pending=None,
            handled={"buddy1": 123},
            finished={"buddy1": 456},
            rpc=AsyncMock(return_value={"accepted": True}),
        )

    def step(self, now):
        with patch.object(f.time, "monotonic", return_value=now):
            return asyncio.run(self.f.step(self.client, self.s))

    def test_forage_after_two_empty_loops(self):
        self.r["interaction"]["goal"]="自主合作生存"
        self.o["buddy"].update(hunger=18)
        self.f.patch(self.r,1)
        self.f.search_count=2
        p=self.f.patch(self.r,30)
        self.assertEqual(p["tasks"][0]["target"],dict(type="inventory",prefab="berries",count=1,allow_search=True))
        self.assertIsNone(self.f.patch(self.r,30,restricted={"inventory"}))
        self.o["buddy"]["prefab"]="wathgrithr"
        self.f.search_count=0
        p=self.f.patch(self.r,30)
        self.assertEqual(p["tasks"][0]["target"]["type"],"explore")
        self.assertFalse(set(p["tasks"][0]["target"]["stop_on_products"]) & f.CARNIVORE_INEDIBLE_PLANTS)
        self.f.search_count=3
        self.assertIsNone(self.f.patch(self.r,30))
        self.o["buddy"]["dead"]=True
        self.assertFalse(self.step(60))
        self.assertIsNone(self.f.key)

    def test_lab_hungry_search_does_not_lock_onto_one_distant_bush(self):
        self.r.update(_lab_short_food=True, unsafe_products=["berries_juicy"])
        self.r["interaction"]["goal"]="自主合作生存"
        self.o["buddy"].update(hunger=18)
        self.o["world"]["day"]=9
        self.f.patch(self.r,1)
        self.f.search_count=2
        task=self.f.patch(self.r,30)["tasks"][0]
        self.assertEqual(task["target"],dict(type="explore",cells=4,stop_on_products=["berries","carrot"]))
        self.assertLessEqual(task["search_budget_seconds"],14)
        self.assertIsNone(self.f.patch(self.r,30,restricted={"explore"}))
        self.f.search_count=4
        self.assertIsNone(self.f.patch(self.r,30))

    def test_local_berry_search_and_blocked_alternative(self):
        self.r["interaction"]["goal"]="自主合作生存"
        self.o["buddy"].update(hunger=18)
        self.f.patch(dict(self.r,_team_berries={"berries_juicy"}),1)
        self.f.search_count=2
        def pick():
            return self.f.patch(self.r,30)["tasks"][0]["target"]["prefab"]
        self.assertEqual(pick(),"berries_juicy")
        self.r["household"]={"blocked":{"buddy1":["berries_juicy"]}}
        self.assertEqual(pick(),"berries")
        self.f.last_food_search="berries"
        self.f.search_count=3
        self.assertEqual(pick(),"carrot")
        self.r["unsafe_products"]=["carrot"]
        self.assertIsNone(self.f.patch(self.r,30))
        self.o["world"]["world_id"]="different"
        self.f.patch(self.r,40)
        self.assertIsNone(self.f.local_berry)

    def test_block_only_repeated_enemy_interruptions_on_optional_supply_routes(self):
        from executor.team_runner import supply_route_blocked
        control=dict(enabled=True,mode="autonomous",goal="建家过冬")
        task=dict(id="harvest",target=dict(type="inventory",prefab="log"))
        interrupted=dict(status="interrupted",reason="enemy_targeting")
        record={}
        def note(t,action=interrupted):
            return supply_route_blocked(control,{},task,record,action,t)
        self.assertEqual([note(t) for t in (1,3,50,52,54)],[False,False,False,False,True])
        self.assertFalse(note(56))
        self.assertFalse(note(57,dict(status="completed")))
        self.assertFalse(note(58))
        self.assertFalse(note(59))
        control["instruction"]="拿块木头"
        self.assertFalse(note(60))
        control["instruction"]=""
        task["target"]["type"]="thermal_comfort"
        self.assertFalse(any(note(t) for t in range(61,70)))
        task["target"]["type"]="explore"
        task["at"]="dawn"
        self.assertFalse(any(note(t) for t in range(71,80)))

    def test_camp_hounds_must_be_distinct_and_close_to_home(self):
        from team_capabilities.camp.buddy_camp import camp_under_threat
        h=dict(prefab="hound",hostile=True,x=20,z=20,guid=1)
        o=dict(places=dict(home=dict(x=20,z=25)),enemies=[h,h,dict(h,x=80,guid=2)])
        self.assertFalse(camp_under_threat(o))
        o["enemies"].append(dict(h,guid=3,prefab="icehound"))
        self.assertTrue(camp_under_threat(o))
        self.assertFalse(camp_under_threat(dict(o,places={})))

    def test_starvation_preempts_only_autonomous_wait(self):
        self.r["interaction"]["goal"]="自主合作生存"
        self.client.pending=True
        self.o["buddy"].update(hunger=10,inventory={"carrot":1})
        self.o.update(foods=[food()])
        self.r["interaction"]["messages"]=[{"text":"等一下"}]
        self.assertFalse(self.step(2))
        self.r["interaction"]["messages"]=[]
        self.assertTrue(self.step(3))
        self.assertEqual(self.client.rpc.call_args.kwargs["board"]["assignments"]["buddy1"]["tasks"][0]["target"]["type"],"eat")

    def test_trio_keeps_last_berry_for_pot_until_hungry(self):
        self.r["interaction"]["goal"] = "自主合作生存"
        self.o["buddy"].update(prefab="wendy", hunger=71.6, inventory={"green_cap": 2, "berries": 1})
        pot = dict(building_id="building:12", phase="closed", items=[], contents_known=True)
        recipe = dict(product="meatballs", ingredients=["berries","green_cap","green_cap","smallmeat"])
        self.o["capabilities"].append("cook_meal")
        self.o.update(foods=[food("berries")], camp_work=dict(available=True, fixtures=[pot], meals=[recipe]),
                      places=dict(buildings=[dict(id="building:12", prefab="cookpot", status="observed")]))

        def snack():
            patch = f.Forager("buddy1").patch(self.r, 10)
            return patch and patch["tasks"][0]["target"].get("type") == "eat"

        self.assertTrue(snack())
        self.r["_lab_short_food"] = True
        self.assertFalse(snack())
        self.o["camp_work"]["meals"].insert(0, dict(product="meatballs",
            ingredients=["berries", "green_cap", "green_cap", "monstermeat"]))
        self.assertFalse(snack())
        self.o["buddy"]["inventory"]["smallmeat"] = 1
        self.assertFalse(snack())
        self.o["buddy"]["inventory"]["berries"] = 2
        self.assertTrue(snack())
        self.o["buddy"]["inventory"]["berries"] = 1
        pot["phase"] = "cooking"
        self.assertTrue(snack())
        pot["phase"] = "closed"
        self.o["buddy"]["hunger"] = 12
        self.assertTrue(snack())

    def test_eat_under_active_light_only(self):
        self.r["interaction"]["goal"]="自主合作生存"
        self.o["world"].update(phase="night",seconds_until_next_phase=45)
        self.o["buddy"].update(hunger=3,inventory={"berries":1,"torch":1})
        self.o["foods"]=[food("berries")]
        self.assertFalse(self.f.patch(self.r,10))
        self.o["equipment"]=[dict(prefab="torch",usable=True,equipped=True,fuel_percent=.5)]
        self.assertEqual(self.f.patch(self.r,12)["tasks"][0]["target"]["type"],"eat")
        self.assertFalse(self.f.patch(self.r,14,restricted={"eat"}))
        self.o["equipment"][0]["fuel_percent"]=.01
        self.assertFalse(self.f.patch(self.r,16))
        self.o["world"].update(phase="day",seconds_until_next_phase=16)
        self.assertEqual(self.f.patch(self.r,18)["tasks"][0]["target"]["type"],"eat")
        self.o["foods"]=[dict(food("berries"),health_delta=-1)]
        self.assertFalse(self.f.patch(self.r,19))

    def test_idle_ration_and_dusk(self):
        self.r["interaction"]["goal"]="自主合作生存"
        self.o["buddy"].update(hunger=107,inventory={"torch":1})
        found(self.o)
        target=self.f.patch(self.r,10)["tasks"][0]["target"]
        self.assertEqual(target,dict(type="inventory",prefab="carrot",count=1,allow_search=False))
        self.o["nearby"][0]["product"]="seeds"
        self.assertFalse(self.f.patch(self.r,12))
        self.o["nearby"][0]["product"]="berries"
        self.o["world"].update(phase="dusk",seconds_until_next_phase=35)
        self.o["buddy"]["hunger"]=10
        self.assertEqual(self.f.patch(self.r,14)["tasks"][0]["target"]["prefab"],"berries")
        self.o["nearby"][0]["distance"]=12
        self.assertFalse(self.f.patch(self.r,15))
        self.o["world"]["phase"]="night"
        self.assertFalse(self.f.patch(self.r,16))

    def test_recover_ground_torch_before_rebuilding(self):
        self.r["interaction"]["goal"]="自主合作生存"
        self.o["buddy"].update(hunger=101,inventory={})
        found(self.o)
        source=self.o["nearby"][0]
        source.update(product="torch",prefab="torch",kind="pickup")
        target=self.f.patch(self.r,10)["tasks"][0]["target"]
        self.assertEqual(target,dict(type="inventory",prefab="torch",count=1,allow_search=False))
        self.r["unsafe_products"]=["torch"]
        self.assertFalse(self.f.patch(self.r,12))
        self.r["unsafe_products"]=[]
        self.o["buddy"].update(inventory={"torch":1},health=37.5,health_cap=37.5,health_max=150)
        source.update(product="flint",prefab="flint")
        self.assertEqual(self.f.patch(self.r,14)["tasks"][0]["target"]["prefab"],"flint")
        self.o["buddy"]["health"]=15
        self.assertFalse(self.f.patch(self.r,16))
        self.o["buddy"]["health"]=37.5
        source.update(kind="mine")
        self.assertFalse(self.f.patch(self.r,18))

    def test_drop_only_obsolete_uncommitted_supply_board_on_death(self):
        from executor.team_runner import disposable_survival_board
        control=dict(enabled=True,mode="autonomous",goal="建家过冬")
        actor=dict(buddy=dict(dead=True))
        board=dict(tasks=[dict(id=str(i),target=dict(type="inventory",prefab="twigs")) for i in range(6)])
        self.assertTrue(disposable_survival_board(control,actor,board))
        for c in [dict(control,instruction="做事"),dict(control,mode="instruction"),dict(control,messages=[{}])]:
            self.assertFalse(disposable_survival_board(c,actor,board))
        self.assertFalse(disposable_survival_board(control,dict(actor,is_self=True),board))
        self.assertFalse(disposable_survival_board(control,dict(buddy=dict(dead=False)),board))
        for kind in ("structure","deposit","give_buddy","farm_plot","cook_meal"):
            board["tasks"][1]["target"]["type"]=kind
            self.assertFalse(disposable_survival_board(control,actor,board))

    def test_lighting_batch_deduplicates_and_respects_hazards(self):
        self.o["buddy"]["hunger"]=124
        self.o["nearby"]=[dict(product="cutgrass",kind="pick",guid=i,distance=i,x=i,z=0)
                          for i in [1,1,2,3,4,5]]
        self.assertEqual(f.lighting_batch(self.o,"cutgrass",0),4)
        self.o["nearby"][3]["kind"]="unconfirmed"
        self.assertEqual(f.lighting_batch(self.o,"cutgrass",0),2)
        self.o["world"]["phase"]="dusk"
        self.assertEqual(f.lighting_batch(self.o,"cutgrass",0),1)
        self.o["world"]["phase"]="day"
        self.o["buddy"]["hunger"]=65
        self.assertEqual(f.lighting_batch(self.o,"cutgrass",0),1)

    def blocked_patch(self, product="twigs"):
        self.client.local_routines=True
        self.r["interaction"]["goal"]="自主合作生存"
        self.o["buddy"].update(hunger=130,inventory={product:2,"torch":1})
        self.r["review_reason"]="search_or_prerequisite_blocked"
        self.f.key=(self.o["world"].get("world_id"),self.o["buddy"].get("guid"),self.r["intent_version"])
        task=dict(id="0_snack_local",title="备火把材料",status="blocked",
                  target=dict(type="inventory",prefab=product,count=4,allow_search=False))
        self.f.owned={task["id"]}
        self.r["current_task_board"]=dict(tasks=[task])
        return task

    def test_release_only_local_unreachable_recovery_leg(self):
        task=self.blocked_patch()
        task.update(title="回收遗物",blocked_reason="move_to_blocked_destination",
                    target=dict(type="move_to",x=57.68,z=-370.37))
        self.f.owned.clear()
        self.assertIsNone(self.f.stalled_batch(self.r,1))
        self.f.owned.add(task["id"])
        self.assertIsNone(self.f.stalled_batch(self.r,7))
        self.assertTrue(self.step(11))
        self.assertNotIn(task["id"],self.f.owned)
        self.assertEqual(self.client.rpc.await_args.args[0],"delete_task")

    def test_blocked_local_batch_yields_only_after_stable_shortfall(self):
        task=self.blocked_patch()
        with patch.object(self.f,"patch",return_value=None), patch.object(self.f,"bulk_step",new=AsyncMock(return_value=False)):
            self.step(10)
            self.step(12)
            self.client.rpc.assert_not_awaited()
            self.o["buddy"]["inventory"]["twigs"]=3
            self.step(13)
            self.client.rpc.assert_not_awaited()
            self.step(16)
        self.client.rpc.assert_awaited_once_with("delete_task",task_id=task["id"],buddy_id="buddy1",version="abc")
        self.assertNotIn(task["id"],self.f.owned)
        self.assertGreater(self.f.stock_after,16)

    def test_local_grass_batch_does_not_cancel_busy_or_unowned_work(self):
        task=self.blocked_patch("cutgrass")
        task["title"]="顺路补库存"
        self.assertIsNone(self.f.stalled_batch(self.r,1))
        self.assertIs(self.f.stalled_batch(self.r,4),task)
        for subject,field,value in (
            (self.r,"active_task_id",task["id"]),
            (self.r,"review_reason","return_at_risk"),
            (self.r["interaction"],"instruction","采树枝"),
            (task,"status","in_progress"),(task,"title","回收遗物"),
            (task["target"],"allow_search",True),(task["target"],"count",40),
            (task["target"],"pickup_guid",55),(task,"depends_on",["prior"]),
            (self.o,"escape",True),(self.o,"action",{"status":"running"}),
        ):
            with self.subTest(field=field),patch.dict(subject,{field:value}):
                self.assertIsNone(self.f.stalled_batch(self.r,5))
                self.assertIsNone(self.f.blocked_batch)
        self.f.owned.clear()
        self.assertIsNone(self.f.stalled_batch(self.r,6))
        self.assertIsNone(self.f.stalled_batch(self.r,12))

    def test_failed_berry_pick_can_yield_to_other_food(self):
        task=self.blocked_patch("berries_juicy")
        task.update(title="自主补给")
        task["target"]["count"]=1
        self.o["buddy"].update(hunger=37,inventory={"torch":1})
        self.f.stalled_batch(self.r,1)
        self.assertTrue(self.step(4))
        self.assertEqual(self.f.missed_food,("berries_juicy",14))
        self.assertEqual(self.f.search_at,0)
        self.assertNotIn("unsafe_products",self.r)
        self.assertNotIn(task["id"],self.f.owned)

    def test_routine_berry_timeout_releases_after_three_seconds(self):
        task=self.blocked_patch("berries_juicy")
        task.update(title="常驻拾取",blocked_reason="action_failed:action_timeout")
        task["target"]["count"]=1
        self.o["buddy"].update(hunger=99,inventory={"torch":1,"log":10,"twigs":8,"cutgrass":7})
        self.assertIsNone(self.f.stalled_batch(self.r,1))
        self.assertIsNone(self.f.stalled_batch(self.r,3))
        self.assertTrue(self.step(4))
        self.client.rpc.assert_awaited_once_with("delete_task",task_id=task["id"],buddy_id="buddy1",version="abc")
        self.assertNotIn(task["id"],self.f.owned)
        self.assertEqual(self.f.missed_pickup,("berries_juicy",24))
        self.assertEqual(self.f.missed_food,("berries_juicy",14))
        self.assertNotIn("unsafe_products",self.r)

    def test_routine_can_leave_unreachable_juicy_drops(self):
        task=self.blocked_patch("berries_juicy")
        task.update(title="常驻拾取",blocked_reason="action_failed:berry_path_blocked")
        task["target"]["count"]=3
        self.assertIsNone(self.f.stalled_batch(self.r,1))
        self.assertIs(self.f.stalled_batch(self.r,4),task)
        task["target"].update(prefab="twigs",count=1)
        self.assertIsNone(self.f.stalled_batch(self.r,8))
        self.assertIsNone(self.f.stalled_batch(self.r,13))

    def test_routine_timeout_only_releases_owned_single_pick(self):
        task=self.blocked_patch("log")
        task.update(title="常驻拾取",blocked_reason="action_failed:action_timeout")
        task["target"]["count"]=3
        for obj,change in ((task,{"blocked_reason":"missing_tool"}),(task["target"],{"count":4}),
                           (task["target"],{"pickup_guid":42}),(self.r["interaction"],{"messages":["hello"]}),
                           (self.o,{"action":{"status":"running"}}),(task,{"depends_on":["other"]})):
            with patch.dict(obj,change):
                self.assertIsNone(self.f.stalled_batch(self.r,1))
                self.assertIsNone(self.f.stalled_batch(self.r,5))
        self.assertIsNone(self.f.stalled_batch(self.r,6))
        self.assertIs(self.f.stalled_batch(self.r,9),task)
        self.f.owned.clear()
        self.assertIsNone(self.f.stalled_batch(self.r,15))

    def test_blocked_batch_version_conflict_does_not_claim_success(self):
        task=self.blocked_patch()
        self.f.stalled_batch(self.r,1)
        self.client.rpc.side_effect=RuntimeError("stale version")
        self.assertFalse(self.step(5))
        self.assertIn(task["id"],self.f.owned)
        self.assertEqual(self.f.stock_after,0)
        self.assertIsNone(self.f.stalled_batch(self.r,6))

    def test_lighting_batch_ignores_unavailable_and_reserved_targets(self):
        self.o["buddy"]["hunger"]=130
        self.o["_team_claimed_guids"]=[1]
        self.o["nearby"]=[dict(product="twigs",kind="pick",guid=i,distance=i,x=i,z=0,can_take=i!=2)
                          for i in (1,2,3,4)]
        self.assertEqual(f.lighting_batch(self.o,"twigs",0),2)

    def test_torch_is_not_a_combat_weapon(self):
        equip=CompanionTasks._combat_gear_equip
        self.o["capabilities"].append("equip")
        gear=self.o["equipment"]=[dict(usable=True,prefab="torch",slot="hands",guid=1,damage=17)]
        self.assertIsNone(equip(self.o))
        gear.append(dict(usable=True,prefab="axe",slot="hands",guid=2,damage=27))
        self.assertEqual(equip(self.o),2)
        self.o["world"]["phase"]="night"
        gear[0]["equipped"]=True
        self.assertIsNone(equip(self.o))

    def test_chain(self):
        o = self.o
        tasks = CompanionTasks()

        def next_step(t):
            self.r["current_task_board"] = tasks.view(o)
            self.assertTrue(self.step(t))
            kw = self.client.rpc.call_args.kwargs
            self.assertEqual(kw["versions"], {"buddy1": "abc"})
            patch = kw["board"]["assignments"]["buddy1"]
            tasks.adopt(validate_plan(patch, self.r), o)
            return tasks.next_action(o)

        task, op, args = next_step(5)
        self.assertEqual(op, "search")
        self.assertIn("carrot", args["products"])
        found(o)
        task, op, args = next_step(12)
        self.assertEqual((op, args["target_guid"]), ("collect", 81))
        o.update(foods=[food()], nearby=[], version=o["version"] + 1)
        o["buddy"]["inventory"] = {"carrot": 1}
        task, op, args = next_step(18)
        self.assertEqual((op, args["prefab"]), ("eat", "carrot"))
        o["buddy"].update(hunger=115, inventory={})
        o.update(foods=[], version=o["version"] + 1)
        tasks.on_result(
            task["id"],
            dict(
                status="completed",
                reason="food_eaten",
                data=dict(task_key=args["task_key"], count=1),
            ),
            o,
        )
        self.r["current_task_board"] = tasks.view(o)
        self.assertFalse(self.step(25))
        self.assertEqual(self.client.rpc.call_count, 3)

    def test_guard(self):
        for key, val in [
            ("ready", False),
            ("is_self", True),
            ("active_task_id", "other"),
            ("review_reason", "return_at_risk"),
        ]:
            self.assertFalse(
                f.Forager().patch(dict(self.r, **{key: val}), 1)
                if key in ("active_task_id", "review_reason")
                else f.autonomous({"members": {"buddy1": dict(self.r, **{key: val})}})
            )
        self.s["paused"] = True
        self.assertFalse(self.step(5))
        self.s["paused"] = False
        self.r["interaction"]["mode"] = "instruction"
        self.assertFalse(self.step(6))
        self.r["interaction"].update(mode="autonomous", messages=[{"source": "voice"}])
        self.assertFalse(self.step(10))
        self.client.rpc.assert_not_called()

    def test_danger(self):
        self.o.update(escape={"status": "escaping"})
        self.assertFalse(self.step(10))
        self.o.pop("escape")
        self.assertFalse(self.step(11))
        self.assertTrue(self.step(13))
        self.client.rpc.assert_called_once()

    def test_light(self):
        for phase, t in [("night", 60), ("dusk", 45), ("day", 28)]:
            self.o["world"].update(phase=phase, seconds_until_next_phase=t)
            self.assertFalse(self.f.patch(self.r, 10))
        self.o["world"].update(phase="day", seconds_until_next_phase=120)
        self.r["current_task_board"] = {
            "tasks": [
                dict(
                    id="lamp",
                    status="ready",
                    target={"type": "equip", "prefab": "torch"},
                )
            ]
        }
        self.assertFalse(self.f.patch(self.r, 10))

    def test_food(self):
        self.o["foods"] = [
            dict(food("monstermeat", 18), health_delta=-15),
            dict(food("raw", 21), sanity_delta=-10),
            food(),
        ]
        self.assertEqual(f.choose(self.o, [], True)["prefab"], "carrot")
        self.o.update(foods=[], perception={"hazards": [dict(x=0, z=1, radius=4)]})
        found(self.o)
        self.assertIsNone(f.choose(self.o, [], False))

    def test_anti_overflow_and_dual_stop(self):
        # At 70/150 (deficit=80), prefer meatballs (+62.5, zero waste) over bonestew (+150).
        self.o["buddy"].update(hunger=70, hunger_max=150)
        self.o["foods"] = [food("bonestew", 150), food("meatballs", 62.5), food("carrot", 12.5)]
        self.assertEqual(self.f.patch(self.r, 8)["tasks"][0]["target"], {"type": "eat", "prefab": "meatballs", "count": 1})
        self.assertTrue(self.f.hungry)

        # At 115/150 (76.7%, deficit=35), eat fitting carried snack (carrot) without foraging.
        self.o["buddy"].update(hunger=115, hunger_max=150)
        self.o["foods"] = [food("bonestew", 150), food("carrot", 12.5)]
        self.assertEqual(self.f.patch(self.r, 10)["tasks"][0]["target"], {"type": "eat", "prefab": "carrot", "count": 1})

        # At 115/150 with only a huge bonestew (+150), do not waste it and exit hungry mode.
        self.o["foods"] = [food("bonestew", 150)]
        self.assertIsNone(self.f.patch(self.r, 12))
        self.assertFalse(self.f.hungry)

        # At 115/150 with empty bag and nearby food, do not go out to forage (>= FORAGE_STOP 75%).
        self.f.hungry = True
        self.o["foods"] = []
        found(self.o)
        self.assertIsNone(self.f.patch(self.r, 14))
        self.assertFalse(self.f.hungry)

        # At 60/150 (<= 50% START) with only bonestew, allow eating it to avoid starvation.
        self.o["buddy"].update(hunger=60, hunger_max=150)
        self.o["foods"] = [food("bonestew", 150)]
        self.assertEqual(f.choose(self.o, [], False)["prefab"], "bonestew")

        # At 128/150 (>= 85% EAT_STOP), stop eating even if small snacks remain.
        self.f.hungry = True
        self.o["buddy"].update(hunger=128, hunger_max=150)
        self.o["foods"] = [food("carrot", 12.5)]
        self.assertIsNone(self.f.patch(self.r, 16))
        self.assertFalse(self.f.hungry)

    def test_idle(self):
        self.o["perception"] = {}
        self.o["buddy"]["hunger"] = 90
        self.assertFalse(self.step(1))
        self.assertTrue(self.client.handled)
        self.o["buddy"]["hunger"] = 74
        self.assertFalse(self.step(4))
        self.assertFalse(self.client.handled)
        self.client.handled["buddy1"] = 123
        self.assertFalse(self.step(7))
        self.assertTrue(self.client.handled)

    def test_follow(self):
        self.o["mode"] = "follow"
        found(self.o)
        tasks = CompanionTasks()
        tasks.adopt(
            validate_plan(
                dict(
                    goal="home",
                    tasks=[
                        dict(id="follow", title="follow", target=dict(type="follow")),
                        dict(
                            id="grass",
                            title="grass",
                            target=dict(type="inventory", prefab="cutgrass", count=5),
                        ),
                    ],
                ),
                self.r,
            ),
            self.o,
        )
        self.r["current_task_board"] = tasks.view(self.o)
        patch = self.f.patch(self.r, 10)
        tasks.adopt(validate_plan(patch, self.r), self.o)
        self.assertEqual(tasks.next_action(self.o)[1], "collect")
        self.assertIn("grass", [t["id"] for t in tasks.plan["tasks"]])

    def test_mcp_voice_integration(self):
        import threading
        from mcp_server.task_service import TaskService
        from mcp_agent import planning_client as pc
        from team_capabilities.voice import buddy_talk
        from team_capabilities.runtime.buddy_roles import Router

        found(self.o)
        controller = dict(mode="autonomous", enabled=True, goal="survive", revision=1)
        packet = {
            "session_id": "offline",
            "state": dict(control=controller, companion=self.o, ready=True),
        }
        actor = SimpleNamespace(
            tasks=CompanionTasks(),
            plan=None,
            active=None,
            basis=None,
            buddy_id="buddy1",
        )
        bridge = SimpleNamespace(
            lock=threading.RLock(),
            observe=lambda: {"state": dict(control=controller, members={"buddy1": {}})},
            member_call=lambda op, uid: packet,
        )
        server = TaskService(bridge)
        server.host = SimpleNamespace(agents={"buddy1": actor})

        async def call_tool(name, args):
            resp = (
                server.planning_state()
                if name == "get_planning_state"
                else server.submit(args["board"], versions=args["versions"])
            )
            return SimpleNamespace(is_error=False, structured_content=resp)

        async def run():
            with (
                tempfile.TemporaryDirectory() as store,
                patch.object(f,"Router",lambda: Router(Path(store))),
                patch.object(pc, "PlanningClient", pc.PlanningClient),
                patch.object(buddy_talk.Voice, "run", lambda self: None),
            ):
                buddy_talk.install()
                f.install()
                cl = pc.PlanningClient(SimpleNamespace(call_tool=call_tool))
                try:
                    await cl.cycle()
                    self.assertEqual(actor.tasks.next_action(self.o)[1], "collect")
                    self.assertIsNone(cl.pending)
                    await cl.cycle()
                    self.assertIsNone(cl.pending)
                    self.o.update(
                        foods=[food()], nearby=[], version=self.o["version"] + 1
                    )
                    self.o["buddy"]["inventory"] = {"carrot": 1}
                    cl.forager.cooldown = 0.0
                    await cl.cycle()
                    self.assertEqual(actor.tasks.next_action(self.o)[1], "eat")
                finally:
                    cl.close()

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
