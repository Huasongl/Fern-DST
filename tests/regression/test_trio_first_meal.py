import asyncio
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from executor.team_runner import idle_leg
from team_capabilities.combat.buddy_hunts import guard_loot
from team_capabilities.execution.buddy_forage import Forager
from team_capabilities.planning.food_handoff import trio_food_review
from team_capabilities.survival.trio_meals import first_meal, limit_search
from .test_squad4_handoff_and_evening import make_squad4, sync_household


class FirstMeal(TestCase):
    def test_outbound_review_is_an_actor_choice_for_all_three_roles(self):
        from copy import deepcopy
        from team_capabilities.planning.field_value import personal_options
        for slot, row in self.rows.items():
            row["observation"]["buddy"]["hunger"] = 10
            row["current_task_board"] = dict(tasks=[
                dict(id="out", blocked_reason="outbound_route_review", target=dict(type="move_to"),
                     route_review=dict(seconds=80, light_seconds=19, snack=0, remaining=-2.5)),
                dict(id="probe", blocked_reason="search_budget_exhausted", target=dict(type="inventory"))])
            before = deepcopy(row)
            info = personal_options(row, slot)
            self.assertEqual(info["恢复远行前复核"][0]["吃这一餐后空返预计饱食"], -2.5)
            self.assertIn("重提", info["取舍"])
            self.assertIn("空搜复核", info)
            self.assertEqual(before, row)

    def test_sanity_reference_uses_remaining_dusk_and_individual_drain(self):
        from copy import deepcopy
        from team_capabilities.planning.field_value import personal_options
        for name, cost in (("wickerbottom", 22.5), ("wendy", 16.9), ("wathgrithr", 22.5), ("wilson", 22.5)):
            row = deepcopy(self.rows["buddy2"])
            obs = row["observation"]
            obs["buddy"].update(prefab=name, sanity=50, sanity_max=250, hunger=90)
            obs["world"].update(phase="day", phase_duration_seconds=dict(day=210, dusk=180, night=90))
            row["_day_balance"] = {"理智": -9}
            prior = deepcopy(row)
            hint = personal_options(row, "buddy2")["理智收支参考"]
            self.assertEqual(hint["当前百分比"], 20)
            self.assertEqual(hint["至天亮地表有光基础消耗"], cost)
            self.assertEqual("角色提醒" in hint, name == "wickerbottom")
            self.assertEqual(prior, row)

    def test_sanity_sources_and_missing_telemetry(self):
        from team_capabilities.planning.field_value import sanity_options
        obs = self.rows["buddy2"]["observation"]
        obs.update(world=dict(phase="dusk", seconds_until_next_phase=30, phase_duration_seconds={"night":90}),
                   library=dict(fresh_caps={"green_cap":1}), capabilities=["eat"], is_self=False,
                   nearby=[dict(prefab="flower", kind="pick", product="petals", can_take=True, distance=8),
                           dict(prefab="petals", kind="pickup", product="petals", can_take=True, distance=1)],
                   foods=[dict(prefab="meatballs", hunger_delta=62.5, sanity_delta=5, health_delta=3, count=1)])
        actor = obs["buddy"]
        actor.update(prefab="wickerbottom", inventory=dict(meatballs=1, green_cap=1),
                     sanity=49, sanity_max=250, health=125)
        hint = sanity_options(obs, [])
        self.assertEqual(hint["至天亮地表有光基础消耗"], 10)
        self.assertEqual(hint["可摘普通花"]["株数"], 1)
        self.assertEqual(hint["未预留即食"][0]["食物"], "meatballs")
        self.assertIn("green_cap_cooked", hint["新鲜菇需近火不充饥"])
        obs["world"].update(phase="night", seconds_until_next_phase=30)
        actor.update(health=12)
        hint = sanity_options(obs, [dict(status="ready", target=dict(type="give_buddy", prefab="meatballs", count=1))])
        self.assertEqual(hint["至天亮地表有光基础消耗"], 2.5)
        self.assertNotIn("未预留即食", hint)
        self.assertNotIn("新鲜菇需近火不充饥", hint)
        del obs["world"]["seconds_until_next_phase"]
        self.assertNotIn("至天亮地表有光基础消耗", sanity_options(obs, []))
        del actor["sanity_max"]
        self.assertIsNone(sanity_options(obs, []))

    def setUp(self):
        self.rows = make_squad4()
        del self.rows["buddy3"]
        # Match the simulated trio even when the local config defaults to two buddies.
        roster = patch("team_capabilities.execution.buddy_forage.buddy_slots", return_value=tuple(self.rows))
        roster.start()
        self.addCleanup(roster.stop)
        self.restricted = {k:set() for k in self.rows}
        for r in self.rows.values():
            r.update(version="v1",intent_version=1)
            o = r["observation"]
            o["buddy"].update(inventory={"torch":1},free_slots=2,in_light=True)
            o.update(foods=[],work_targets=[],equipment=[])
        self.hunter = self.rows["buddy4"]
        self.o = self.hunter["observation"]
        self.g = self.o["buddy"]
        self.g.update(hunger=33.2,hunger_max=120,health=200,health_max=200,free_slots=5)
        self.w = self.rows["buddy1"]["observation"]["buddy"]
        self.k = self.rows["buddy2"]["observation"]["buddy"]
        self.g["inventory"].update({f"spare{i}":1 for i in range(12)})
        self.legs = dict(guid=987,prefab="froglegs",product="froglegs",kind="pickup",
                         x=1,z=2,can_take=True,distance=1)
        sync_household(self.rows)
        trio_food_review(self.rows)

    def test_personal_hound_kit_advice_before_attack(self):
        from team_capabilities.planning.field_value import personal_options
        for slot, row in self.rows.items():
            obs = row["observation"]
            obs["buddy"]["inventory"] = dict(axe=1, pickaxe=1, cutgrass=3, torch=1)
            obs["containers"] = [dict(prefab="treasurechest", contents_known=False)]
            advice = personal_options(row, slot)["防犬准备"]
            self.assertEqual(advice["长矛随身缺料"], {"twigs": 2, "flint": 1})
            self.assertIn("头盔", advice)
            obs["buddy"]["inventory"] = dict(twigs=2, flint=1, rope=1)
            self.assertEqual(personal_options(row, slot)["防犬准备"]["长矛随身缺料"], {})
            obs["equipment"] = [dict(prefab="spear", usable=True, damage=34),
                                dict(prefab="footballhat", usable=True, armor_percent=.6)]
            self.assertNotIn("防犬准备", personal_options(row, slot))
            obs["buddy"]["inventory"].update(footballhat=1)
            obs["equipment"][1]["armor_percent"] = .1
            self.assertIn("头盔", personal_options(row, slot)["防犬准备"])

    def action(self,busy=()):
        return first_meal(self.rows,self.restricted,busy)

    def submit(self):
        key,target = self.action()
        self.rows[key]["_trio_meal"] = target
        client = SimpleNamespace(pending=False,local_routines=True,
                                 urgent_offers={key:{"肉食支援":target}},rpc=AsyncMock(return_value=dict(accepted=True)))
        asyncio.run(Forager(key).step(client,dict(members=self.rows)))
        client.rpc.assert_awaited_once()
        sent = client.rpc.await_args.kwargs["board"]["assignments"][key]
        self.assertEqual(sent["tasks"][0]["target"],target)
        return target

    def test_physical_capacity_and_claims(self):
        self.o["nearby"]=[self.legs]
        self.assertEqual(guard_loot(self.hunter,())["pickup_guid"],987)
        self.assertEqual(self.submit()["pickup_guid"],987)
        self.g["free_slots"]=0
        self.assertIsNone(guard_loot(self.hunter,()))
        self.assertIsNone(self.action())
        self.g["free_slots"]=5
        self.o["_team_claimed_guids"]=[987]
        self.assertIsNone(self.action())

    def test_idle_search_leaves_visible_food_enabled(self):
        self.o["capabilities"].append("search")
        self.o["perception"]["points"]=[dict(id="p1",x=0,z=-12)]
        self.assertIsNone(idle_leg(self.o,"buddy4",[],managed_hunter=True))
        self.o["nearby"]=[self.legs]
        self.assertEqual(idle_leg(self.o,"buddy4",[],managed_hunter=True)[0],"collect")

    def test_idle_pickup_checks_empty_slots_including_pack(self):
        self.o["nearby"]=[self.legs]
        self.g.update(items=[{}]*16,free_slots=0,pack_free_slots=2)
        self.assertEqual(idle_leg(self.o,"buddy4",[],managed_hunter=True)[0],"collect")
        self.g["pack_free_slots"]=0
        self.assertIsNone(idle_leg(self.o,"buddy4",[],managed_hunter=True))

    def test_lab_gardener_can_offer_verified_surplus_on_site(self):
        r=self.rows["buddy2"]
        self.k.update(hunger=95)
        self.k["inventory"]["meatballs"]=2
        r["observation"]["foods"]=[dict(prefab="meatballs",count=2,hunger_delta=62,
                                         health_delta=3,sanity_delta=5,freshness="fresh")]
        hh=sync_household(self.rows)
        self.assertIsNone(self.action())
        r["_lab_short_food"]=True
        self.assertEqual(self.submit(),dict(type="give_buddy",target_buddy_id="buddy4",prefab="meatballs",count=1))
        self.assertIsNone(self.action({"buddy4"}))
        self.k["position"]["x"]=10
        self.assertIsNone(self.action())
        self.k["position"]["x"]=0
        hh["members"]["buddy2"]["available"]={}
        self.assertIsNone(self.action())

    def test_return_to_camp_with_verified_ration(self):
        self.w.update(position=dict(x=44,z=0),hunger=90)
        self.w["inventory"]["froglegs"]=1
        sync_household(self.rows)
        self.assertEqual(self.submit(),dict(type="return_home",home_id="home:1"))
        self.rows["buddy1"]["observation"]["world"]["phase"]="night"
        self.assertIsNone(self.action())

    def test_remote_delivery_is_an_option_not_an_interrupt(self):
        from pathlib import Path
        from unittest.mock import patch
        from .test_buddy_autonomy import SnapshotClient, fern_client, load_config
        self.w.update(position=dict(x=44,z=0),hunger=90)
        self.w["inventory"]["froglegs"]=1
        for slot,row in self.rows.items():
            row.update(review_reason=None)
            obs=row["observation"]
            obs.update(owner=dict(guid=2),host_manager=slot=="buddy2")
            obs["buddy"].update(guid=int(slot[-1]))
        sync_household(self.rows)
        cfg=load_config(Path(__file__).resolve().parents[2]/"team_config.example.json")
        cfg["default_backend"]={"type":"codex","session_mode":"persistent"}
        for entry in cfg["buddies"].values():
            entry.pop("backend",None)
        with (patch.object(fern_client,"load_config",return_value=cfg),
              patch.object(fern_client,"buddy_slots",return_value=list(self.rows)),
              patch.object(fern_client.work,"buddy_slots",return_value=list(self.rows))):
            client=fern_client.with_foraging(SnapshotClient)(self.rows)
            client.roles.take=AsyncMock(return_value=set())
            client.external_backend=object()
            asyncio.run(client.rpc("get_planning_state"))
            self.assertTrue(client.individual_enabled)
            self.assertNotIn("buddy1",client.submitted)
            from team_capabilities.planning.trio_supply import personal_options
            options = personal_options(self.rows["buddy1"], "buddy1")
            self.assertEqual(options["有余力时可选"]["候选"]["type"], "return_home")
            self.assertNotIn("_trio_meal", self.rows["buddy1"])

    def test_bring_leaf_meat_home_before_sanity_and_hunger_collapse(self):
        self.o["capabilities"] += ["home"]
        self.o["places"] = dict(home=dict(id="home:1", x=0,z=0))
        self.o["world"].update(phase="day", seconds_until_next_phase=110)
        self.g.update(hunger=42, sanity=33, sanity_max=120, position=dict(x=95,z=4))
        self.g["inventory"]["plantmeat"] = 2
        sync_household(self.rows)
        self.assertEqual(self.submit(), dict(type="return_home", home_id="home:1"))
        self.g["hunger"] = 2
        self.assertIsNone(self.action())
        self.g["hunger"] = 42
        self.o["world"]["seconds_until_next_phase"] = 20
        self.assertIsNone(self.action())
        self.o["world"]["seconds_until_next_phase"] = 110
        self.o["refueling"] = dict(targets=[dict(prefab="firepit", lit=True, distance=3)])
        self.assertIsNone(self.action())

    def test_cattle_hint_requires_a_free_bell_and_native_permission(self):
        from team_capabilities.planning.trio_supply import supply_route
        farmer = self.rows["buddy2"]
        o = farmer["observation"]
        o.update(places=dict(home=dict(x=0,z=0)), equipment=[dict(prefab=p, usable=True)
                 for p in ("footballhat", "spear")], beefalo_hunt=dict(bell_guid=84))
        o["world"].update(phase="day", seconds_until_next_phase=250)
        self.k.update(health=125, health_max=125, hunger=100, hunger_max=150, sanity=99, sanity_max=150)
        self.k["inventory"]["meatballs"] = 1
        farmer["current_task_board"]["world_map"] = dict(field_notes=[dict(prefab="beefalo", x=150,z=0)])
        self.assertNotIn("优先复查地标", supply_route(farmer))
        o["capabilities"].append("beefalo_bell")
        self.assertEqual(supply_route(farmer)["优先复查地标"]["prefab"], "beefalo")
        o["beefalo_hunt"]["other_bond"] = True
        self.assertNotIn("优先复查地标", supply_route(farmer))

    def test_pond_budget_prices_detour_and_whole_trip_separately_for_all_roles(self):
        from team_capabilities.planning.field_value import personal_options
        for slot, row in self.rows.items():
            o = row["observation"]
            o["buddy"].update(hunger=52, position=dict(x=0,z=0))
            o["places"] = dict(home=dict(x=0,z=0))
            row["current_task_board"] = dict(world_map=dict(field_notes=[dict(prefab="pond",x=120,z=0)]),
                                             search_memory=dict(pursuit_landings=[dict(x=5,z=0)]))
            row["household"] = dict(hunt_marks=[])
            options = personal_options(row, slot)
            self.assertEqual(options["追击受阻点"], [dict(x=5,z=0)])
            estimate = options["巡塘估算"]
            self.assertLess(estimate["只获一条烤食估净增"], 0)
            self.assertEqual(estimate["绕路至少回本条数"], 2)
            self.assertIn("绕路", estimate["取舍"])
            o["buddy"]["position"]["x"] = 220
            estimate = personal_options(row,slot)["巡塘估算"]
            self.assertLess(estimate["只获一条烤食估净增"], 0)
            self.assertEqual(estimate["绕路至少回本条数"],1)
            self.assertAlmostEqual(estimate["比直返多耗"],3.1)
            o["buddy"]["hunger"] = 4
            self.assertIn("断粮", personal_options(row,slot)["巡塘估算"]["取舍"])
            row["household"]["hunt_marks"] = [dict(kind="pond",x=120,z=0,frog_recheck_days=.2)]
            self.assertNotIn("评估点", personal_options(row,slot)["巡塘估算"])

    def test_field_value_is_shared_by_solo_and_other_roles(self):
        from team_capabilities.planning.field_value import personal_options
        from team_capabilities.runtime.buddy_roles import Router
        from pathlib import Path
        from tempfile import TemporaryDirectory
        self.g.update(prefab="wilson", hunger=80, position=dict(x=0,z=0), guid=51)
        self.o["places"] = dict(home=dict(x=0,z=0))
        self.o["world"].update(day=3)
        self.hunter["current_task_board"] = dict(world_map=dict(
            field_notes=[dict(prefab="beefalo",x=100,z=0)]))
        with TemporaryDirectory() as tmp:
            router = Router(Path(tmp))
            solo = {"buddy1": self.hunter}
            router.update(solo, 1)
            self.g["hunger"] -= 7
            router.update(solo, 2)
            result = personal_options(self.hunter, "buddy1")
            self.assertIn("牛群", result["食物与物资联程参考"])
            self.assertEqual(result["相对今日首次观测变化"]["饱食"], -7)
            self.o["world"].update(day=2)
            router.update(solo, 3)
            self.assertEqual(personal_options(self.hunter, "buddy1")["相对今日首次观测变化"]["饱食"], 0)

    def test_field_value_is_advisory_and_no_credit_for_possible_drops(self):
        from team_capabilities.planning.trio_supply import personal_options
        for slot, row in self.rows.items():
            obs = row["observation"]
            obs["buddy"].update(position=dict(x=0, z=0), hunger=47)
            obs["places"] = dict(home=dict(x=0, z=0))
            notes = [dict(prefab=p, x=120, z=0, guid=10) for p in
                     ("beefalo", "beehive", "spiderden", "tallbirdnest")]
            obs["enemies"] = [dict(prefab="hound")]
            row.setdefault("current_task_board", {})["world_map"] = dict(field_notes=notes)
            options = personal_options(row, slot)
            self.assertEqual(options["一昼夜基础消耗后余缺"], -28)
            self.assertIn("猎犬", options)
            self.assertIn("1/6", options["蜂蜜"])
            trips = options["食物与物资联程参考"]
            self.assertIn("蛛巢", trips)
            self.assertEqual(trips["牛群"]["牛帽尚缺"], {"牛毛":8, "角":1})
            self.assertNotIn("guid", trips["牛群"]["复查点"])
            self.assertGreater(trips["牛群"]["若猎成全烤净饱食"], trips["矿区"]["若猎成全烤净饱食"])
            self.assertLess(trips["牛群"]["空返估余饱食"], trips["矿区"]["空返估余饱食"])
            notes[1]["depleted"] = True
            self.assertNotIn("野蜂巢", personal_options(row, slot)["食物与物资联程参考"])

    def test_scout_with_provisions_and_only_engage_verified_outer_bird(self):
        from team_capabilities.planning.trio_supply import supply_route
        from team_capabilities.planning.wathgrithr_outlook import hunt_and_safety
        self.o["capabilities"] += ["combat","equip","search","move"]
        self.o["equipment"] = [dict(prefab=p, usable=True) for p in ("spear_wathgrithr","wathgrithrhat")]
        self.o["places"] = dict(home=dict(x=0,z=0))
        self.o["world"].update(seconds_until_next_phase=240, phase="day", season="autumn")
        self.g.update(health=170, sanity=100, sanity_max=120, hunger=86, position=dict(x=0,z=0))
        notes = [dict(prefab="spiderden", x=i, z=1) for i in range(12)]
        notes += [dict(prefab="beefalo",x=210,z=0), dict(prefab="tallbirdnest",x=171,z=0,
                  resources=["ice","tallbirdegg"],guid=888)]
        board = self.hunter.setdefault("current_task_board", {})
        board["world_map"] = dict(field_notes=notes)
        self.assertIn("先备路粮", supply_route(self.hunter))
        self.g["inventory"]["meatballs"] = 1
        site = supply_route(self.hunter)["优先复查地标"]
        self.assertEqual(site["prefab"], "tallbirdnest")
        self.assertNotIn("guid", site)
        self.assertEqual(site["resources"], ["ice","tallbirdegg"])
        self.assertIn("beefalo", [p["prefab"] for p in hunt_and_safety(self.o,board)["历史目击需复查"]])
        self.assertIsNone(self.action())
        self.g["sanity"] = 3
        self.assertNotIn("优先复查地标", supply_route(self.hunter))
        self.g["sanity"] = 90
        self.o["world"]["seconds_until_next_phase"] = 65
        self.assertNotIn("优先复查地标", supply_route(self.hunter))
        self.o["world"]["seconds_until_next_phase"] = 240
        del self.g["inventory"]["meatballs"]
        self.o["enemies"] = [dict(prefab="tallbird",guid=42,x=3,z=2,distance=3,health=400,hostile=False)]
        sync_household(self.rows)
        self.hunter["household"]["hunt_marks"] = []
        self.assertEqual(supply_route(self.hunter)["现场候选"], dict(type="attack", target_guid=42, min_health_ratio=.50))
        self.assertNotIn("现场候选", supply_route(self.hunter, {"attack"}))
        self.assertIsNone(self.action())
        self.g["hunger"] = 10
        self.assertNotIn("现场候选", supply_route(self.hunter))
        self.g["hunger"] = 86
        self.o["enemies"].append(dict(self.o["enemies"][0],guid=43))
        self.assertNotIn("现场候选", supply_route(self.hunter))
        self.o["enemies"][1].update(x=8, distance=8)
        self.g["inventory"]["meatballs"] = 1
        self.assertEqual(supply_route(self.hunter)["现场候选"]["target_guid"], 42)
        self.o["enemies"].append(dict(self.o["enemies"][0],guid=44,x=11,distance=11))
        self.assertEqual(supply_route(self.hunter)["现场候选"]["target_guid"], 42)
        self.o["enemies"][-1].update(prefab="hound",hostile=True)
        self.assertNotIn("现场候选", supply_route(self.hunter))

    def test_two_people_trading_do_not_block_a_third(self):
        self.o["capabilities"] += ["combat","equip","search","move"]
        self.o["equipment"] = [dict(prefab=p,usable=True) for p in ("spear_wathgrithr","wathgrithrhat")]
        hh = self.hunter["household"]
        hh.update(hunt_marks=[], transfers=[dict(sender="buddy1", recipient="buddy2", prefab="cutstone")])
        self.o["enemies"] = [dict(prefab="frog", guid=42, x=3, z=2, distance=3, health=100, hostile=False)]
        self.assertEqual(self.action()[1]["target_guid"], 42)
        hh["transfers"][0]["recipient"] = "buddy4"
        self.assertIsNone(self.action())
        hh["transfers"] = [{}]
        self.assertIsNone(self.action())

    def test_hunt_before_courier_except_in_reach_emergency(self):
        self.o["capabilities"] += ["combat","equip","search","move"]
        self.o["equipment"] = [dict(prefab=p,usable=True) for p in ("spear_wathgrithr","wathgrithrhat")]
        self.w.update(position=dict(x=44,z=0),hunger=90)
        self.w["inventory"]["meatballs"] = 1
        sync_household(self.rows)
        self.hunter["household"]["hunt_marks"] = []
        self.o["enemies"] = [dict(prefab="frog", guid=42, x=3, z=2, distance=3, health=100, hostile=False)]
        self.assertEqual(self.action()[1]["target_guid"], 42)
        self.assertEqual(trio_food_review(self.rows), {"buddy4"})
        self.g["hunger"] = 10
        self.w["position"] = dict(self.g["position"])
        sync_household(self.rows)
        slot,target = self.action()
        self.assertEqual((slot,target["type"]), ("buddy1","give_buddy"))
        from team_capabilities.planning.food_handoff import optional_transfer
        self.assertFalse(optional_transfer(self.rows, slot, target))
        self.g["hunger"] = 35
        self.assertTrue(optional_transfer(self.rows, slot, target))

    def test_optional_search_budget_and_trip_cost(self):
        from team_capabilities.planning.trio_supply import personal_options, scout_defaults
        self.o["places"] = dict(home=dict(x=0,z=0))
        self.g.update(hunger=22, position=dict(x=45,z=0))
        self.hunter["current_task_board"] = dict(world_map=dict(field_notes=[dict(prefab="tallbirdnest", x=175,z=0)]))
        options = personal_options(self.hunter,"buddy4")
        self.assertLess(options["矿区成本"]["不吃路粮预计剩余"],0)
        for item in ("carrot","froglegs"):
            blank = dict(type="inventory",prefab=item,count=2)
            selected = dict(blank,search_budget_seconds=95)
            real = dict(blank,pickup_guid=42)
            payload = dict(assignments=dict(buddy1=dict(tasks=[blank,selected,real])))
            self.assertTrue(scout_defaults(payload, self.rows))
            self.assertEqual(blank["search_budget_seconds"],25)
            self.assertEqual(selected["search_budget_seconds"],95)
            self.assertNotIn("search_budget_seconds",real)
            self.assertFalse(scout_defaults(payload, self.rows))
        self.rows["buddy1"]["interaction"]["instruction"]="继续找"
        self.assertFalse(scout_defaults(dict(assignments=dict(buddy1=dict(tasks=[
            dict(type="inventory", prefab="carrot", count=2)]))), self.rows))

    def test_verified_close_game_not_a_rabbit_chase(self):
        self.o["capabilities"]+=["combat","equip","search","move"]
        self.o["equipment"]=[dict(prefab=p,usable=True) for p in ("spear_wathgrithr","wathgrithrhat")]
        self.hunter["household"]["hunt_marks"]=[]
        pos = self.g["position"]
        prey = dict(prefab="rabbit",guid=42,x=pos["x"]+1,z=pos["z"],distance=1,health=25,hostile=False)
        self.o["enemies"]=[prey]
        self.assertEqual(self.submit()["target_guid"],42)
        prey.update(x=pos["x"]+7,distance=7)
        self.assertIsNone(self.action())
        prey.update(prefab="perd")
        self.assertEqual(self.submit()["target_guid"],42)
        self.o["perception"] = dict(hazards=[dict(prefab="spiderden")])
        self.assertIsNone(self.action())

    def test_verified_lone_prey_only(self):
        self.o["capabilities"]+=["combat","equip","search","move"]
        self.o["equipment"]=[dict(prefab=p,usable=True) for p in ("spear_wathgrithr","wathgrithrhat")]
        self.hunter["household"]["hunt_marks"]=[]
        self.o["enemies"]=[dict(prefab="frog",guid=42,x=3,z=2,distance=3,health=100,hostile=False)]
        self.assertEqual(self.submit()["target_guid"],42)
        self.o["enemies"].append(dict(self.o["enemies"][0],guid=43))
        self.assertIsNone(self.action())

    def test_no_first_meal_on_player_message_or_cross_world(self):
        self.o["nearby"]=[self.legs]
        self.hunter["interaction"]["instruction"]="原地等"
        self.assertIsNone(self.action())
        self.hunter["interaction"]["instruction"]=None
        self.o["world"]["world_id"]="other"
        self.assertIsNone(self.action())

    def test_live_rabbit_needs_new_owner_check_before_returning_meat(self):
        peer = self.rows["buddy1"]["observation"]
        for obs in (self.o, peer):
            obs.setdefault("capabilities", []).append("prepare_rabbit")
        self.w.update(sanity=200, sanity_max=200, hunger=90, hunger_max=150)
        self.g["inventory"]["rabbit"] = 1
        held = dict(guid=710, ready=True)
        self.o["camp_work"] = dict(rabbit_meal=held)
        sync_household(self.rows)
        self.assertEqual(self.submit(), dict(type="prepare_rabbit", target_guid=710))
        held["ready"] = False
        self.assertEqual(self.submit(), dict(type="give_buddy", target_buddy_id="buddy1", prefab="rabbit", count=1))
        self.w["sanity"] = 3
        self.assertIsNone(self.action())
        self.w["sanity"] = 200
        self.assertIsNone(self.action({"buddy1"}))
        del self.g["inventory"]["rabbit"]
        self.w["inventory"]["rabbit"] = 1
        peer["camp_work"] = dict(rabbit_meal=held)
        sync_household(self.rows)
        self.assertIsNone(self.action())
        held["ready"] = True
        self.assertEqual(self.submit(), dict(type="prepare_rabbit", target_guid=710))
        del self.w["inventory"]["rabbit"]
        self.w["inventory"]["smallmeat"] = 1
        sync_household(self.rows)
        self.assertEqual(self.submit(), dict(type="give_buddy", target_buddy_id="buddy4", prefab="smallmeat", count=1))

    def test_meat_once_only_within_reach(self):
        self.w["inventory"]["froglegs"]=1
        sync_household(self.rows)
        self.assertEqual(self.submit(),dict(type="give_buddy",target_buddy_id="buddy4",prefab="froglegs",count=1))
        self.assertIsNone(self.action({"buddy4"}))
        self.g["inventory"]["froglegs"]=1
        self.assertIsNone(self.action())

    def test_carrot_for_nearby_gardener(self):
        self.k.update(hunger=20)
        self.g.update(hunger=14.375)
        self.g["inventory"]["carrot"]=1
        for row in self.rows.values():
            o=row["observation"]
            o["world"]["phase"]="night"
            o["refueling"]=dict(targets=[dict(lit=True,prefab="campfire",distance=2)])
        sync_household(self.rows)
        self.assertEqual(self.submit(),dict(type="give_buddy",target_buddy_id="buddy2",prefab="carrot",count=1))
        self.k["in_light"]=False
        self.assertIsNone(self.action())
        self.k["in_light"]=True
        self.k["position"]["x"]=5
        self.assertIsNone(self.action())

    def test_recent_drop_recheck_expires(self):
        self.o["capabilities"].append("move")
        source=dict(product="froglegs",prefab="froglegs",x=16,z=2,age_seconds=6,available_when_seen=True)
        self.hunter["current_task_board"]["search_memory"]={"sources":[source]}
        self.assertEqual(self.action()[1]["type"],"move_to")
        source["age_seconds"]=25
        self.assertIsNone(self.action())

    def test_no_takeover_and_no_reserved_portion(self):
        self.w["inventory"]["froglegs"]=1
        hh=sync_household(self.rows)
        for key in ("buddy1","buddy4"):
            row=self.rows[key]
            row["interaction"]["messages"]=["player"]
            self.assertIsNone(self.action())
            row["interaction"]["messages"]=[]
            row["paused"]=True
            self.assertIsNone(self.action())
            row["paused"]=False
        hh["members"]["buddy1"]["reserved"]={"froglegs":1}
        self.assertIsNone(self.action())

    def test_day7_filler_is_local_without_meat_but_player_and_real_targets_survive(self):
        self.g.update(hunger=77,inventory={"torch":1})
        def search(**kw):
            target = dict(type="inventory",prefab="carrot",count=1,**kw)
            limit_search(dict(tasks=[dict(target=target)]), self.hunter)
            return target.get("allow_search",True)
        self.assertFalse(search())
        self.assertTrue(search(source_prefabs=["carrot_planted"]))
        self.g["inventory"]["froglegs"]=1
        self.assertTrue(search())
        self.g["inventory"].clear()
        self.hunter["interaction"]["instruction"]="player"
        self.assertTrue(search())

    def test_day7_reserve_and_give_sandwich_over_raw_rabbit(self):
        from team_capabilities.planning.food_handoff import spare_for_peer
        self.g.update(hunger=2,position=dict(x=500,z=0))
        self.w.update(hunger=52.1875,inventory=dict(frogglebunwich=1,smallmeat=1,torch=1))
        self.rows["buddy1"]["observation"]["foods"]=[dict(prefab="frogglebunwich",count=1,
                hunger_delta=37.5,health_delta=20,sanity_delta=5)]
        sync_household(self.rows)
        self.assertEqual(spare_for_peer("buddy1",self.rows),"frogglebunwich")
        self.assertIsNone(self.action())
        self.g["position"]=dict(x=1,z=0)
        sync_household(self.rows)
        self.assertEqual(self.submit(),dict(type="give_buddy",target_buddy_id="buddy4",prefab="frogglebunwich",count=1))
        self.w["hunger"]=28
        self.assertIsNone(spare_for_peer("buddy1",self.rows))
        self.assertIsNone(self.action())
        self.w["hunger"]=52
        self.g["inventory"]["smallmeat"]=1
        self.assertIsNone(spare_for_peer("buddy1",self.rows))

    def test_day9_petals_and_mixed_scout_do_not_use_up_last_meal_window(self):
        self.g.update(hunger=21, hunger_max=120, sanity=27)
        flowers = dict(target=dict(type="inventory",prefab="petals",count=10))
        picked = dict(target=dict(type="inventory",prefab="petals",count=8,pickup_guid=43))
        scout = dict(target=dict(type="explore",cells=4,stop_on_products=["plantmeat","monstermeat","meat"]))
        known = dict(target=dict(type="explore",cells=6,stop_on_products=["meat"],stop_on_pois=["rabbithole"]))
        limit_search(dict(tasks=[flowers,picked,scout,known]),self.hunter)
        self.assertFalse(flowers["target"]["allow_search"])
        self.assertEqual(flowers["target"]["count"],10)
        self.assertNotIn("allow_search",picked["target"])
        self.assertEqual((scout["target"]["cells"],scout["search_budget_seconds"],scout["search_budget_distance"]),(4,10,24))
        from executor.companion_tasks import validate_target
        self.assertEqual(validate_target(scout["target"])["cells"], 4)
        self.assertEqual(known["target"]["cells"],6)

    def test_bound_blind_hunt_and_berry_search_only(self):
        scout=dict(target=dict(type="explore",cells=16,stop_on_products=["meat","froglegs"]))
        walk=dict(target=dict(type="move_to",x=2,z=4))
        berry=dict(target=dict(type="inventory",prefab="berries_juicy",count=3),search_budget_seconds=12)
        plan=dict(tasks=[scout,walk,berry])
        limit_search(plan,self.hunter)
        self.assertEqual((scout["target"]["cells"],scout["search_budget_seconds"]),(4,18))
        self.assertNotIn("search_budget_distance",walk)
        self.assertNotIn("search_budget_distance",berry)
        self.assertFalse(berry["target"]["allow_search"])
        # The gardener gets a separate plan, not the hunter's local-only target.
        berry=dict(target=dict(type="inventory",prefab="berries_juicy",count=3),search_budget_seconds=12)
        self.k["hunger"]=40
        limit_search(dict(tasks=[berry]),self.rows["buddy2"])
        self.assertEqual((berry["search_budget_distance"],berry["search_budget_seconds"],berry["target"]["count"]),(48,12,3))
        self.hunter["interaction"]["instruction"]="player"
        scout["target"]["cells"]=16
        limit_search(plan,self.hunter)
        self.assertEqual(scout["target"]["cells"],16)
