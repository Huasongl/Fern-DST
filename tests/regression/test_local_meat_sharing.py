"""The dialogue is flavor; sharing must not create an autonomous pursuit."""
from unittest import TestCase

from .test_squad4_handoff_and_evening import make_squad4, sync_household
from team_capabilities.planning.food_handoff import check_sharing
from team_capabilities.camp.buddy_camp_pantry import CampPantry, lit_camp_fire
from team_capabilities.combat.buddy_hunts import route
from team_capabilities.camp.buddy_camp_dispatch import CampDispatch
from team_capabilities.execution.buddy_rendezvous import plan_rendezvous
from team_capabilities.survival.buddy_ration20 import keep_meat, ration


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

    def test_spare_drumsticks_after_one_raw_frogleg_handoff(self):
        row=self.rows["buddy1"]
        self.w.update(hunger=111,hunger_max=150,inventory=dict(drumstick=2))
        self.g.update(hunger=18,inventory=dict(froglegs=1))
        self.sync()
        self.assertTrue(keep_meat(row))
        self.w["hunger"]=82.5
        self.assertFalse(keep_meat(row))
        self.w["hunger"]=111
        for stock in (dict(froglegs=1,smallmeat=1),dict(froglegs_cooked=1)):
            self.g["inventory"]=stock
            self.sync()
            self.assertFalse(keep_meat(row))
        self.g["inventory"]={}
        self.sync()
        self.assertTrue(keep_meat(row))
        self.hh["members"]["buddy4"]["dead"]=True
        self.assertFalse(keep_meat(row))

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

    def test_daytime_guard_steps_for_spare_meat_before_emergency(self):
        self.w.update(position=dict(x=0,z=0),hunger=74,hunger_max=150,inventory=dict(drumstick=2))
        self.g.update(position=dict(x=4.5,z=0),hunger=60)
        for row in self.rows.values():
            o=row["observation"]
            o["world"].update(day=4,phase="day",seconds_until_next_phase=160)
            o["capabilities"].append("move")
        camp=CampDispatch()
        cfg=dict(independent_squad=True)
        self.sync()
        self.assertNotEqual(CampPantry().orders(self.rows,0,{}).get("buddy4",{}).get("type"),"move_to")
        self.w["hunger"]=130
        self.sync()
        step=camp.plan(self.rows,1,{},cfg=cfg).get("buddy4")
        self.assertIsNotNone(step)
        self.assertEqual(step[1],dict(type="move_to",x=0,z=0,arrival_radius=2.5))
        self.g["position"]["x"]=2.5
        self.sync()
        self.assertEqual(camp.plan(self.rows,3,{},cfg=cfg)["buddy1"][1],
                         dict(type="give_buddy",target_buddy_id="buddy4",prefab="drumstick",count=1))

    def test_early_meal_step_stays_local_and_daytime_only(self):
        self.rows["buddy4"]["observation"]["capabilities"].append("move")
        for phase,hunger,x,dx in (("dusk",44,0,4.5),("night",44,0,4.5),("day",61,0,4.5),
                                  ("day",44,-4,8),("day",44,40,4.5)):
            with self.subTest(phase=phase,hunger=hunger,x=x):
                self.w.update(position=dict(x=x,z=0),hunger=130,hunger_max=150)
                self.g.update(position=dict(x=x+dx,z=0),hunger=hunger)
                for row in self.rows.values():
                    row["observation"]["world"]["phase"]=phase
                    row["observation"]["equipment"]=[dict(prefab="torch",equipped=True,usable=True)]
                self.sync()
                order=CampPantry().orders(self.rows,1,{}).get("buddy4",{})
                self.assertNotEqual(order.get("type"),"move_to")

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

    def test_dusk_bag_torches_allow_one_native_step_then_give(self):
        from team_capabilities.camp.buddy_camp_pantry import _lit_meal_step
        guard,donor=self.rows["buddy4"],self.rows["buddy1"]
        self.w.update(position=dict(x=1,z=0),hunger=101,inventory=dict(drumstick=2,torch=1))
        self.g.update(position=dict(x=5.2,z=0),hunger=24)
        guard["current_task_board"]["tasks"]=[dict(id="d4_camp_emergency_meal",status="blocked",
                                                     target=dict(type="hunger_ratio"))]
        for row in self.rows.values():
            o=row["observation"]
            o["world"].update(day=4,phase="dusk",seconds_until_next_phase=45)
            o["capabilities"].append("move")
            o["equipment"]=[]
        self.sync()
        self.assertTrue(_lit_meal_step(guard,donor,4.2))
        camp=CampDispatch()
        cfg=dict(independent_squad=True)
        step=camp.plan(self.rows,1,{},cfg=cfg)["buddy4"][1]
        self.assertEqual(step,dict(type="move_to",x=1,z=0,arrival_radius=2.5))
        self.assertEqual(camp.board("buddy4",guard)["cancel_task_ids"],[])
        self.g["position"]["x"]=step["x"]+step["arrival_radius"]
        self.sync()
        gift=camp.plan(self.rows,3,{},cfg=cfg)["buddy1"][1]
        self.assertEqual(gift,dict(type="give_buddy",target_buddy_id="buddy4",prefab="drumstick",count=1))
        for row in self.rows.values():
            row["observation"]["world"]["phase"]="night"
        self.assertFalse(_lit_meal_step(guard,donor,2.5))
        self.assertNotIn("buddy1",camp.plan(self.rows,4,{},cfg=cfg))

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

    def _round20_campfire(self, phase):
        night = phase == "night"
        home = dict(x=-421.38, z=-133.25)
        fire = dict(id="building:119928", prefab="campfire", status="observed", x=-416, z=-134)
        guard, donor = self.rows["buddy4"], self.rows["buddy1"]
        self.w.update(position=dict(x=-414.57, z=-130.25), in_light=True, health=150,
                      hunger=95 if night else 87, hunger_max=150, inventory=dict(drumstick=2, froglegs=1))
        self.g.update(position=dict(x=-418.54, z=-133.41), in_light=True, hunger=7.97, inventory={})
        if not night:
            # 3.73 units from the donor, who is 7.44 units from home.
            self.g.update(position=dict(x=-417.55, z=-132.49), hunger=0, health=26.56, health_max=200)
        goal = dict(id="d4_emergency_meat_meal", status="blocked", target=dict(type="hunger_ratio"))
        if night:
            guard["current_task_board"]["tasks"] = [goal]
        else:
            # Both actors had finished unequipping their torches at dawn.
            for row in (guard, donor):
                row["review_reason"] = "all_tasks_completed"
                row["current_task_board"]["tasks"] = [
                    dict(id="stow_torch", status="done", target=dict(type="unequip", prefab="torch"))]
        for row in self.rows.values():
            o = row["observation"]
            o["world"].update(day=4 if night else 5, phase=phase, seconds_until_next_phase=40 if night else 240)
            o["places"]["home"].update(home)
            row["camp_portal"].update(home)
            o["capabilities"].append("move")
        torch = dict(prefab="torch", usable=True, equipped=True, fuel_percent=.75)
        donor["observation"]["equipment"] = [torch] if night else []
        donor["observation"]["foods"] = [
            dict(prefab=p, count=n, hunger_delta=12.5, health_delta=0, sanity_delta=-10)
            for p, n in self.w["inventory"].items()]
        guard["observation"]["equipment"] = []
        for row, distance in ((guard, 2.61 if night else 2.16), (donor, 4.01)):
            o = row["observation"]
            o["places"]["buildings"] = [fire]
            o["perception"]["hazards"] = [dict(guid=119928, prefab="campfire", kind="fire",
                                              x=-416, z=-134, radius=4)]
            o["refueling"] = dict(targets=[dict(building_id=fire["id"], prefab="campfire",
                                               lit=True, distance=distance)])
        self.sync()
        return guard, donor, fire, goal

    def _round20_meal(self, phase):
        from executor.board_contract import validate_plan
        from executor.companion_tasks import CompanionTasks

        guard, donor, fire, goal = self._round20_campfire(phase)
        dispatch = CampDispatch()

        def plan(now):
            self.sync()
            orders = dispatch.plan(self.rows, now, {}, cfg={"independent_squad": True})
            return {slot: target for slot, (_, target) in orders.items()}

        self.assertEqual(lit_camp_fire(guard), fire)
        self.assertEqual(lit_camp_fire(donor), fire)
        orders = plan(1)
        self.assertEqual(orders.get("buddy4"), dict(type="move_to", arrival_radius=2.5, **self.w["position"]))
        if phase == "night":
            self.assertNotIn(goal["id"], dispatch.board("buddy4", guard)["cancel_task_ids"])
        self.assertNotIn("buddy1", orders)

        self.g["position"] = dict(x=-416, z=-132)
        guard["observation"]["refueling"]["targets"][0]["distance"] = 2
        gift = plan(5).get("buddy1")
        self.assertIn(gift, [dict(self.give["target"], prefab=p) for p in ("drumstick", "froglegs")])

        meat = gift["prefab"]
        self.w["inventory"][meat] -= 1
        for item in donor["observation"]["foods"]:
            item["count"] = self.w["inventory"][item["prefab"]]
        self.g["inventory"][meat] = 1
        guard["observation"]["foods"] = [dict(prefab=meat, count=1, hunger_delta=12.5,
                                             health_delta=0, sanity_delta=-10)]
        self.assertEqual(plan(9).get("buddy4"), dict(type="eat", prefab=meat, count=1))
        runner = CompanionTasks()
        runner.adopt(validate_plan(dispatch.board("buddy4", guard), guard), guard["observation"])
        _, action, args = runner.next_action(guard["observation"])
        self.assertEqual(action, "eat")
        self.assertTrue(args["roast_nearby"])

    def test_round20_night_blocked_hunger_at_campfire_edge(self):
        self._round20_meal("night")

    def test_round20_day_five_starving_guard_at_campfire_edge(self):
        self._round20_meal("day")

    def _day_five_kept_meat(self, phase):
        guard, donor, fire, _ = self._round20_campfire(phase)
        self.w["position"] = dict(x=-416, z=-130.38)
        self.g.update(position=dict(x=-416, z=-132), hunger=0, health=20, health_max=200)
        donor["observation"]["refueling"]["targets"][0]["distance"] = 3.62
        guard["observation"]["refueling"]["targets"][0]["distance"] = 2
        for row in (guard, donor):
            row["current_task_board"]["tasks"] = []
            o = row["observation"]
            o["world"]["day"] = 5
            o["buddy"].pop("in_light")
            o["equipment"] = []
        self.sync()
        # Replay the donor's travel ration allocation from the live snapshot.
        account = self.hh["members"]["buddy1"]
        account.update(keep=dict(self.w["inventory"]), available={})
        return guard, donor, fire, account

    def test_day_five_missing_light_watcher_give_then_eat(self):
        from team_capabilities.camp.buddy_supply import camp_work_risk
        from team_capabilities.execution.buddy_forage import lit_here

        for phase in ("day", "night"):
            with self.subTest(phase=phase):
                guard, donor, fire, account = self._day_five_kept_meat(phase)
                self.assertFalse(lit_here(donor["observation"]))
                for row in (guard, donor):
                    self.assertEqual(lit_camp_fire(row), fire)
                    self.assertFalse(camp_work_risk(row))
                dispatch = CampDispatch()
                orders = dispatch.plan(self.rows, 1, {}, cfg={"independent_squad": True})
                gift = orders["buddy1"][1]
                meat = gift["prefab"]
                self.assertIn(meat, account["keep"])
                self.assertNotIn(meat, account["available"])
                self.assertEqual(gift, dict(self.give["target"], prefab=meat))
                check_sharing(dict(tasks=[dict(target=gift)]), "buddy1", self.rows)

                self.w["inventory"][meat] -= 1
                self.g["inventory"][meat] = 1
                guard["observation"]["foods"] = [dict(prefab=meat, count=1, hunger_delta=12.5,
                                                       health_delta=0, sanity_delta=-10)]
                self.sync()
                orders = dispatch.plan(self.rows, 5, {}, cfg={"independent_squad": True})
                self.assertEqual(orders["buddy4"][1], dict(type="eat", prefab=meat, count=1))

                self.w["in_light"] = False
                self.assertIsNone(lit_camp_fire(donor))
                self.assertTrue(camp_work_risk(donor))

    def test_kept_ration_requires_an_idle_urgent_unreserved_handoff(self):
        guard, donor, _, account = self._day_five_kept_meat("day")
        self.g["hunger"] = 24  # 20% inclusive
        plan = dict(tasks=[self.give])
        check_sharing(plan, "buddy1", self.rows)
        for obj, key, value in (
                (self.g, "hunger", 24.01), (self.g, "hunger", -1), (self.g, "prefab", "wendy"),
                (self.g, "position", dict(x=-416, z=-133.39)), (self.w, "prefab", "wathgrithr"),
                (self.w, "hunger", 75), (self.w, "health", 67.5), (account, "verified", False),
                (account, "reserved", dict(froglegs=1)), (account, "keep", {}),
                (donor, "active_task_id", "mine"), (guard, "active_task_id", "hunt"),
                (self.give["target"], "count", 2), (plan, "tasks", [self.give, self.give]),
                (plan, "cancel_task_ids", ["mine"])):
            with self.subTest(key=key, value=value):
                old = obj.get(key)
                obj[key] = value
                with self.assertRaises(ValueError):
                    check_sharing(plan, "buddy1", self.rows)
                obj[key] = old

    def test_round20_only_the_observed_lit_campfire_is_safe(self):
        from team_capabilities.camp.buddy_supply import expedition_risk
        from team_capabilities.survival.buddy_ration20 import _idle

        _, donor, _, _ = self._round20_campfire("day")
        o = donor["observation"]
        hazard = o["perception"]["hazards"][0]
        self.assertTrue(expedition_risk(o))
        self.assertEqual(CampPantry().orders(self.rows, 1, {})["buddy4"]["type"], "move_to")
        wildfire = dict(guid=999, prefab="evergreen", kind="fire", x=-416, z=-134, radius=4)
        for hazards in ([wildfire], [hazard, wildfire], [hazard, dict(kind="hostile")],
                        [dict(hazard, guid=999)], [dict(hazard, kind="hostile")]):
            with self.subTest(hazards=hazards):
                o["perception"]["hazards"] = hazards
                self.assertFalse(_idle(donor, "buddy1", o["world"]["world_id"], lit_camp=True))
                self.assertNotIn("buddy4", CampPantry().orders(self.rows, 1, {}))
        o["perception"]["hazards"] = [hazard]
        for obj, key, value in ((o, "escape", True), (self.w, "overheating", True),
                                (o["refueling"]["targets"][0], "lit", False)):
            with self.subTest(key=key):
                old = obj[key]
                obj[key] = value
                self.assertFalse(_idle(donor, "buddy1", o["world"]["world_id"], lit_camp=True))
                obj[key] = old

    def test_round20_no_night_gift_far_from_camp(self):
        guard, donor, _, _ = self._round20_campfire("night")
        home = guard["camp_portal"]
        # Even with torches and a gap of only two units, no night gift far from camp.
        for row in (guard, donor):
            row["observation"]["refueling"]["targets"] = []
            row["observation"]["perception"]["hazards"] = []
        guard["observation"]["equipment"] = donor["observation"]["equipment"]
        self.g["position"] = dict(x=home["x"]+13, z=home["z"])
        self.w["position"] = dict(x=home["x"]+15, z=home["z"])
        self.sync()
        orders = CampDispatch().plan(self.rows, 40, {}, cfg={"independent_squad": True})
        self.assertFalse(any(t["type"] == "give_buddy" for _, t in orders.values()))

    def test_blocked_meal_step_perimeter_limits(self):
        self.rows["buddy4"]["current_task_board"]["tasks"] = [
            dict(id="meal", status="blocked", target=dict(type="hunger_ratio"))]
        self.w.update(hunger=95, inventory=dict(drumstick=2))
        for row in self.rows.values():
            o = row["observation"]
            o["capabilities"].append("move")
            o["equipment"] = [dict(prefab="torch", usable=True, equipped=True, fuel_percent=.75)]
        for phase, guard_x, donor_x, allowed in (
                ("night", 2, 10, True), ("night", 1.99, 10, False), ("night", 3, 10.01, False),
                ("day", 5, 10, True), ("day", 4.99, 10, False), ("day", 6, 10.01, False)):
            with self.subTest(phase=phase, guard_x=guard_x, donor_x=donor_x):
                for row in self.rows.values():
                    row["observation"]["world"].update(day=5, phase=phase)
                self.g["position"] = dict(x=guard_x, z=0)
                self.w["position"] = dict(x=donor_x, z=0)
                self.sync()
                orders = CampDispatch().plan(self.rows, 1, {}, cfg={"independent_squad": True})
                step = orders.get("buddy4", (None, {}))[1]
                self.assertEqual(step.get("type") == "move_to", allowed, step)

    def test_lit_campfire_approach_then_give_without_equipped_torches(self):
        from team_capabilities.camp.buddy_camp_pantry import _lit_meal_step
        from team_capabilities.execution.buddy_forage import lit_here
        guard,donor=self.rows["buddy4"],self.rows["buddy1"]
        self.w.update(position=dict(x=3.49,z=0),hunger=130,inventory=dict(drumstick=2,froglegs=1))
        self.g.update(position=dict(x=-3.49,z=0),hunger=8.4,inventory={})
        for row in (guard,donor):
            o=row["observation"]
            o["buddy"]["in_light"]=True
            o["equipment"]=[]
            o["capabilities"]+=["move","give_buddy"]
            o["places"]["buildings"]=[dict(id="building:42",prefab="campfire",status="observed",x=0,z=5)]
            o["refueling"]=dict(targets=[dict(building_id="building:42",prefab="campfire",lit=True,distance=6.1)])
            self.assertFalse(lit_here(o))
        for phase in ("dusk","night"):
            with self.subTest(phase=phase):
                dispatch=CampDispatch()
                for row in self.rows.values():
                    row["observation"]["world"].update(day=4,phase=phase,seconds_until_next_phase=40)
                self.g["position"]=dict(x=-3.49,z=0)
                guard["observation"]["refueling"]["targets"][0]["distance"]=6.1
                guard["current_task_board"]["tasks"]=[] if phase=="dusk" else [
                    dict(id="0_snack_torch",status="blocked",target=dict(type="equip",prefab="torch"))]
                self.sync()
                self.assertTrue(_lit_meal_step(guard,donor,6.98))
                self.assertTrue(_lit_meal_step(guard,donor,8))
                self.assertFalse(_lit_meal_step(guard,donor,8.01))
                self.w["in_light"]=False
                self.assertFalse(_lit_meal_step(guard,donor,6.98))
                self.w["in_light"]=True
                orders=dispatch.plan(self.rows,1,{},cfg={"independent_squad":True})
                step=orders["buddy4"][1]
                self.assertEqual(step["type"],"move_to")
                self.assertTrue(dispatch.board("buddy4",guard))
                self.assertNotIn("buddy1",orders)
                self.g.update(position=dict(x=step["x"],z=step["z"]),hunger=5.3)
                guard["observation"]["refueling"]["targets"][0]["distance"]=5.48
                self.sync()
                orders=dispatch.plan(self.rows,5,{},cfg={"independent_squad":True})
                self.assertEqual(orders["buddy1"][1],dict(type="give_buddy",target_buddy_id="buddy4",
                                                          prefab="froglegs",count=1))

    def test_backpack_ration_handoff_and_loose_pickup(self):
        self.w["position"]=dict(x=-101,z=247)
        self.g.update(free_slots=4,items=[{}]*14)
        self.sync()
        self.assertEqual(ration(self.rows)["buddy1"],self.give["target"])
        self.g["free_slots"]=0
        self.assertNotIn("buddy1",ration(self.rows))
        o=self.rows["buddy4"]["observation"]
        o["nearby"]=[dict(guid=501,prefab="froglegs",product="froglegs",kind="pickup",
                          can_take=True,distance=1,x=-101,z=247)]
        self.assertNotIn("buddy4",ration(self.rows))
        self.g["free_slots"]=4
        self.assertEqual(ration(self.rows)["buddy4"]["prefab"],"froglegs")

    def test_day_five_emergency_meat_in_reach_outside_portal_circle(self):
        self.w.update(position=dict(x=-426.59,z=-139.2),inventory=dict(smallmeat=1),hunger=106.5)
        self.g.update(position=dict(x=-426.24,z=-141.76),hunger=9.2)
        for phase in ("day","dusk","night"):
            with self.subTest(phase=phase):
                for r in self.rows.values():
                    o = r["observation"]
                    o["world"].update(day=5,phase=phase)
                    o["places"]["home"].update(x=-420,z=-132)
                    o["buddy"]["in_light"] = True
                    o["equipment"] = [dict(prefab="torch",usable=True,equipped=True)]
                self.sync()
                # Daytime rescue must beat review. At night even deferred gifts must stay local.
                orders = CampDispatch().plan(self.rows,1,{},cfg=dict(independent_squad=True),
                                             handoff_only={"buddy1"} if phase=="day" else set())
                gifts = [t for _,t in orders.values() if t["type"]=="give_buddy"]
                self.assertEqual(gifts,[dict(self.give["target"],prefab="smallmeat")] if phase=="day" else [])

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

    def test_last_kept_smallmeat_only_for_starving_guard_in_lit_camp(self):
        self.w.update(position=dict(x=0,z=0),inventory=dict(smallmeat=1),hunger_max=150,health_max=150)
        self.g.update(position=dict(x=1.8,z=0),inventory={},health=50,health_max=200)
        self.rows["buddy1"]["observation"]["foods"]=[
            dict(prefab="smallmeat",hunger_delta=12.5,health_delta=0,sanity_delta=0)]
        self.rows["buddy4"]["current_task_board"]["tasks"]=[
            dict(id="d4_check_smallmeat",status="blocked",target=dict(type="inventory",prefab="smallmeat",count=1)),
            dict(id="d4_eat_smallmeat",status="blocked",depends_on=["d4_check_smallmeat"],
                 target=dict(type="eat",prefab="smallmeat"))]
        gift=dict(type="give_buddy",target_buddy_id="buddy4",prefab="smallmeat",count=1)
        for phase in ("dusk","night"):
            for row in self.rows.values():
                o=row["observation"]
                o["world"].update(day=4,phase=phase,seconds_until_next_phase=45)
                o["buddy"]["in_light"]=True
                o["equipment"]=[dict(prefab="torch",usable=True,equipped=True)]
                o["refueling"]=dict(targets=[dict(building_id="building:42",prefab="campfire",lit=True,distance=2)])
            for hunger,health,guard,share in ((94.5,150,8.28,True),(94.5,150,24,True),
                                              (94.5,150,25,False),(75,150,8.28,False),(94.5,67.5,8.28,False)):
                with self.subTest(phase=phase,hunger=hunger,health=health,guard=guard):
                    self.w.update(hunger=hunger,health=health)
                    self.g["hunger"]=guard
                    self.sync()
                    self.assertEqual(self.hh["members"]["buddy1"]["keep"],dict(smallmeat=1))
                    orders=CampDispatch().plan(self.rows,1,{},cfg={"independent_squad":True})
                    gifts=[target for slot,(_,target) in orders.items()
                           if slot=="buddy1" and target["type"]=="give_buddy"]
                    self.assertEqual(gifts,[gift] if share else [])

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
