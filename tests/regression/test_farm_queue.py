"""Observed 3x3 farm batches, from compact AI board to native receipts."""
import unittest

from executor.board_contract import expand_assignment, validate_plan
from executor.companion_tasks import CompanionTasks, validate_target
from team_capabilities.food.buddy_fields import field_plan
from . import test_solo_quarry


def option(key, x=-306, **extra):
    return dict(id=key, action="farm_" + key.split("_")[0], tile_x=x, tile_z=-166, **extra)


class FarmQueue(unittest.TestCase):
    def setUp(self):
        fx = test_solo_quarry.SoloQuarry()
        fx.setUp()
        self.row, self.o, self.b = fx.row, fx.o, fx.b
        self.b.update(prefab="wickerbottom", position=dict(x=-306, z=-166), inventory={"seeds": 6})
        self.o.update(capabilities=["farm_plot", "collect"], enemies=[], nearby=[], work_targets=[],
                      farm=dict(fields=1, near_home=False, options=[], grid=[
                          dict(x=-306, z=-166, phase="ready", aligned=9, mounds=9, crops=0, debris=0)]))
        self.o["world"].update(phase="day", season="autumn")
        self.ctrl = CompanionTasks()

    def offer(self, *opts):
        self.o["farm"]["options"] = list(opts)

    def adopt(self, count):
        plan = dict(goal="育种", reply="我把这一垄种好。", tasks=[dict(
            id="row", priority=1, type="farm_plot", plot_id=self.o["farm"]["options"][0]["id"], count=count)])
        self.ctrl.adopt(validate_plan(expand_assignment(plan, self.row), self.row), self.o)

    def stroke(self, reason, ticket, op="farm_plot"):
        task, kind, args = self.ctrl.next_action(self.o)
        self.assertEqual(kind, op, args)
        self.ctrl.note_action(task, kind, args)
        ack = dict(id=ticket, status="completed", reason=reason, op=op)
        self.assertTrue(self.ctrl.on_result("row", ack, self.o))
        self.assertFalse(self.ctrl.on_result("row", ack, self.o))
        return args

    def test_food_first_between_strokes(self):
        self.offer(option("tend_80"),option("tend_81"))
        self.ctrl.search.watch_supply = True
        self.b.update(hunger=75,hunger_max=150)
        self.adopt(2)
        self.stroke("tended","first")
        self.offer(option("tend_81"))
        self.b["hunger"] = 9.375
        self.assertNotEqual(self.ctrl.next_action(self.o)[1], "farm_plot")
        self.b["hunger"] = 45
        self.assertEqual(self.stroke("tended","second")["plot_id"],"tend_81")

    def test_day9_food_task_runs_before_focused_tending(self):
        self.offer(option("tend_80"))
        self.ctrl.search.watch_supply = True
        self.b.update(hunger=9.375,hunger_max=150)
        self.o["nearby"] = [dict(product="carrot",prefab="carrot",kind="pickup",guid=42,
                                 distance=1,can_take=True,x=-305,z=-166)]
        plan = dict(goal="先补餐", reply="先吃点。", tasks=[
            dict(id="tend",priority=1,focus=True,type="farm_plot",plot_id="tend_80"),
            dict(id="food",priority=2,type="inventory",prefab="carrot",count=1,allow_search=False)])
        self.ctrl.adopt(validate_plan(expand_assignment(plan, self.row), self.row), self.o)
        task, op, _ = self.ctrl.next_action(self.o)
        self.assertEqual((task["id"],op),("food","collect"))

    def test_hungry_harvest_stays_available(self):
        self.offer(option("gather_80"))
        self.ctrl.search.watch_supply = True
        self.b.update(hunger=5,hunger_max=150)
        plan = dict(goal="收菜", reply="先收菜。", tasks=[dict(
            id="row", priority=1, type="farm_plot", plot_id="gather_80")])
        self.ctrl.adopt(validate_plan(expand_assignment(plan, self.row), self.row), self.o)
        self.assertEqual(self.ctrl.next_action(self.o)[1], "farm_plot")

    def test_seed_run(self):
        self.offer(option("sow_30_seeds", seed="seeds"))
        self.assertEqual(field_plan(self.o, {})["下一步"]["count"], 6)
        self.adopt(6)
        for i in range(6):
            key = f"sow_{30+i}_seeds"
            self.offer(option("tend_80"), option(key, seed="seeds"))
            self.assertEqual(self.stroke("sown", str(i)), dict(plot_id=key))
            self.b["inventory"]["seeds"] -= 1
            row = self.ctrl.view(self.o)["tasks"][0]
            self.assertEqual(row["progress"], dict(current=i+1, required=6))
            self.assertEqual(row["status"] == "done", i == 5)

    def test_clear_pickup_then_till_nine(self):
        self.o["farm"]["grid"][0].update(phase="till", aligned=0, mounds=0)
        self.offer(option("till_-3073_-1673"))
        self.assertEqual(field_plan(self.o, {})["下一步"]["count"], 9)
        self.adopt(9)
        item = dict(kind="pickup", can_take=True, prefab="nitre", product="nitre",
                    x=-305.28, z=-164.19, distance=2, guid=77)
        self.o["nearby"] = [dict(item, owner_guid=2, guid=44), dict(item, x=-303, guid=45), item]
        self.assertEqual(self.stroke("inventory_increased", "pickup", "collect"), dict(target_guid=77))
        self.o["nearby"].pop()
        for i in range(9):
            key = f"till_{-3073 + 13*(i%3)}_{-1673 + 13*(i//3)}"
            self.offer(option(key))
            self.assertEqual(self.stroke("tilled", str(i)), dict(plot_id=key))
        self.assertEqual(self.ctrl.view(self.o)["tasks"][0]["status"], "done")

    def test_no_retarget_to_next_field_or_wrong_seed(self):
        self.offer(option("sow_30_seeds", seed="seeds"))
        self.adopt(2)
        self.stroke("sown", "first")
        for opt in (option("sow_31_seeds", -302, seed="seeds"), option("sow_30_seeds", seed="seeds"),
                    option("sow_32_potato_seeds", seed="potato_seeds")):
            self.offer(opt)
            self.assertEqual(self.ctrl.next_action(self.o)[1], "needs_replan")
        self.offer(option("sow_31_seeds", seed="seeds"))
        self.o["world"]["phase"] = "night"
        self.assertEqual(self.ctrl.next_action(self.o)[1], "needs_replan")
        self.o["world"]["phase"] = "day"
        self.b["inventory"].clear()
        self.assertEqual(self.ctrl.next_action(self.o)[1], "needs_replan")

    def test_reserve_only_unplanted_seed(self):
        from common.camp_work import pending_food
        task = dict(target=dict(type="farm_plot", plot_id="sow_99_seeds", count=6),
                    status="in_progress", progress=dict(current=2, required=6))
        self.assertEqual(pending_food(self.o, [task]), {"seeds": 4})
        task["status"] = "blocked"
        self.assertFalse(pending_food(self.o, [task]))

    def test_tend_level_weed_and_interruption(self):
        for prefix, reason in [("tend", "tended"), ("level", "mound_levelled"), ("weed", "weed_removed")]:
            self.ctrl = CompanionTasks()
            self.offer(option(prefix + "_38"))
            self.adopt(2)
            self.stroke(reason, "one")
            self.offer(option(prefix + "_41"))
            self.o["escape"] = True
            self.assertEqual(self.ctrl.next_action(self.o)[1], "needs_replan")
            self.o["escape"] = False
            self.stroke(reason, "two")
            self.assertEqual(self.ctrl.view(self.o)["tasks"][0]["status"], "done")

    def test_last_two_cells_blocked_by_loose_nitre(self):
        self.o["farm"]["grid"][0].update(phase="blocked", aligned=7, mounds=7)
        self.o["nearby"] = [dict(kind="pickup", can_take=True, prefab="nitre", product="nitre",
                                x=-305.28, z=-164.19, distance=1.32, guid=119232)]
        result = field_plan(self.o, {})["下一步"]
        self.assertEqual(validate_target(result)["pickup_guid"], 119232)
        self.assertFalse(result["allow_search"])
        self.o["_team_claimed_guids"] = [119232]
        self.assertNotIn("下一步", field_plan(self.o, {}))

    def test_passers_skip_then_revisit_without_false_credit(self):
        now = [20.]
        self.ctrl = CompanionTasks(clock=lambda: now[0])
        first = option("sow_31_seeds", seed="seeds")
        self.offer(first)
        self.adopt(2)
        self.o["farm"]["grid"][0]["occupied_now"] = True
        self.offer(option("sow_32_seeds", seed="seeds"))
        self.assertEqual(self.stroke("sown", "s1"), {"plot_id": "sow_32_seeds"})
        self.offer()
        self.assertEqual(self.ctrl.next_action(self.o)[1], "waiting_resource")
        now[0] += 1
        self.offer(first)
        self.o["farm"]["grid"][0].pop("occupied_now")
        self.assertEqual(self.stroke("sown", "s2"), {"plot_id": first["id"]})
        self.assertEqual(self.ctrl.view(self.o)["tasks"][0]["status"], "done")

    def test_permanent_block_returns_control(self):
        now = [20.]
        self.ctrl = CompanionTasks(clock=lambda: now[0])
        self.offer(option("sow_31_seeds", seed="seeds"))
        self.adopt(2)
        self.o["farm"]["grid"][0]["occupied_now"] = True
        self.offer()
        self.assertEqual(self.ctrl.next_action(self.o)[1], "waiting_resource")
        now[0] += 4
        self.assertEqual(self.ctrl.next_action(self.o)[1], "needs_replan")
        self.assertEqual(self.ctrl.view(self.o)["tasks"][0]["progress"]["current"], 0)

    def test_reject_unbounded_or_unsupported(self):
        for key, count in [("sow_1_seeds", 0), ("tend_2", True), ("level_3", 10), ("pick_2", 2)]:
            with self.assertRaises(ValueError):
                validate_target(dict(type="farm_plot", plot_id=key, count=count))
        self.offer(dict(id="till_1_2", action="farm_till"))
        self.adopt(1)
        self.assertEqual(self.ctrl.next_action(self.o)[1], "farm_plot")

    def plant_options(self, **seeds):
        self.b["inventory"] = seeds
        self.o["world"].update(remaining_days_in_season=10)
        self.o["farm"].update(tile=dict(x=-306,z=-166,counts={},plants=0),giant_checks=[])
        self.offer(*(option(f"sow_{100+i}_{s}", seed=s, cell=i)
                     for i in range(1,10) for s in seeds))

    def adopt_plan(self, target):
        plan = dict(goal="连种", reply="这块先试一轮。", tasks=[dict(id="row", priority=1, **target)])
        self.ctrl.adopt(validate_plan(expand_assignment(plan, self.row), self.row), self.o)

    def test_named_corners_and_edges(self):
        self.plant_options(tomato_seeds=4, potato_seeds=4, seeds=1)
        farm = self.o["farm"]
        for _ in range(2):
            self.ctrl = CompanionTasks()
            plan = field_plan(self.o,{})
            self.assertEqual(plan["养分净偏差"],0)
            first = plan["下一步"]
            seed = plan["优先播种"]
            crop = seed.split("_")[0]
            ids = [1,3,7,9] if crop == "tomato" else [2,4,6,8]
            self.assertEqual(first["cells"],ids)
            self.adopt_plan(first)
            for i in ids:
                self.assertEqual(self.stroke("sown",str(i))["plot_id"],f"sow_{100+i}_{seed}")
                self.b["inventory"][seed] -= 1
                farm["options"] = [v for v in farm["options"] if v["cell"] != i]
                farm["giant_checks"].append(dict(tile_x=-306,tile_z=-166,cell=i,crop=crop))
                farm["tile"]["plants"]+=1
                farm["tile"]["counts"][crop]=farm["tile"]["counts"].get(crop,0)+1
                farm["grid"][0]["mounds"]-=1
        self.assertNotIn("下一步",field_plan(self.o,{}))
        self.assertEqual({o["cell"] for o in farm["options"]},{5})

    def test_reconsider_stock_season_and_verified_bank(self):
        self.plant_options(tomato_seeds=3, potato_seeds=4, seeds=8)
        self.assertNotIn("配种布局",field_plan(self.o,{}))
        self.o["farm"]["seed_bin"]=81
        self.o["containers"]=[dict(guid=81,prefab="treasurechest",contents_known=True,
                                   items_complete=True,items=[dict(prefab="tomato_seeds",count=1)])]
        plan=field_plan(self.o,{})
        self.assertIn("配种布局",plan)
        if plan["优先播种"] == "tomato_seeds":
            self.assertEqual(plan["下一步"]["count"],3)
        self.o["containers"][0]["busy"]=True
        self.assertNotIn("配种布局",field_plan(self.o,{}))
        self.plant_options(tomato_seeds=5,potato_seeds=5,pumpkin_seeds=4)
        self.o["world"]["season"]="winter"
        self.assertEqual(set(field_plan(self.o,{})["配种布局"]),{"potato","pumpkin"})
        self.o["world"]["remaining_days_in_season"]=1
        self.assertNotIn("配种布局",field_plan(self.o,{}))

    def test_old_plant_on_edge_preserved_and_other_tile_not_counted(self):
        self.plant_options(tomato_seeds=3,potato_seeds=4,seeds=2)
        f = self.o["farm"]
        f["tile"].update(plants=1,counts={"tomato":1})
        check = dict(tile_x=-302,tile_z=-166,cell=2,crop="tomato",stage=2,family=1)
        f["giant_checks"] = [check]
        self.assertNotIn("配种布局",field_plan(self.o,{}))
        check["tile_x"] = -306
        self.assertEqual(field_plan(self.o,{})["配种布局"]["tomato"],[2,4,6,8])
        check["excluded"] = True
        fallback = field_plan(self.o,{})
        self.assertNotIn("配种布局",fallback)
        self.assertEqual(fallback["优先播种"],"seeds")
        self.assertEqual(fallback["下一步"]["count"],2)

    def test_cells_never_switch_pattern_on_block(self):
        self.plant_options(tomato_seeds=4,potato_seeds=4)
        target = dict(type="farm_plot",plot_id="sow_101_tomato_seeds",cells=[1,3,7,9],count=4)
        self.adopt_plan(target)
        self.o["farm"]["grid"][0]["occupied_now"]=True
        for i in (3,7,9,1):
            self.o["farm"]["options"]=[option(f"sow_{100+j}_tomato_seeds",seed="tomato_seeds",cell=j)
                                      for j in (2,5,i)]
            self.assertEqual(self.stroke("sown",str(i))["plot_id"],f"sow_{100+i}_tomato_seeds")
        for cells in ([1,3,1,9],[0,1,2,3],[True,3,7,9],[1,3],[]):
            with self.assertRaises(ValueError):
                validate_target(dict(target,cells=cells))

    def test_care_doses_only_initial_tiles(self):
        for kind,suffix,reason in [("water","","watered"),("feed","_poop","fertilized_soil")]:
            self.ctrl=CompanionTasks()
            first=option(kind+"_31"+suffix)
            second=option(kind+"_32"+suffix,-302)
            self.offer(first,second)
            target=field_plan(self.o,{})["下一步"]
            self.assertEqual(target["count"],2)
            self.adopt_plan(target)
            self.stroke(reason,"first")
            self.offer(option(kind+"_45"+suffix),option(kind+"_46"+suffix,-298))
            self.assertEqual(self.ctrl.next_action(self.o)[1],"needs_replan")
            self.offer(first,second)
            self.assertEqual(self.stroke(reason,"second")["plot_id"],second["id"])

    def test_stage_patrol_two_tiles(self):
        farm=self.o["farm"]
        farm["grid"][0].update(demand=[0,4,0],nutrients=[9,0,0],debris=1,wet=False)
        farm["grid"].append(dict(x=-302,z=-166,phase="ready",wet=True))
        farm["giant_checks"]=[dict(tile_x=x,tile_z=-166,cell=3,crop="tomato",stage=stage,
                                   stress=stress,untended=True,family=4)
                              for x,stage,stress in [(-306,2,1),(-302,3,2)]]
        a,b=field_plan(self.o,{})["逐田巡查"]
        self.assertEqual(a["本阶段缺肥"],[0,4,0])
        self.assertEqual(a["杂草或杂物"],1)
        self.assertEqual(a["分阶段"][0]["压力临界"],[3])
        self.assertEqual(b["分阶段"][0]["失去巨大资格"],[3])
        self.assertNotIn("土壤缺水",b)
        farm["giant_checks"][0].update(stage=3,untended=False)
        current=field_plan(self.o,{})["逐田巡查"][0]["分阶段"][0]
        self.assertEqual(current["阶段"],3)
        self.assertNotIn("待照料",current)
