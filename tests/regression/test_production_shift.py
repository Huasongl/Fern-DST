"""Production and reassignment on four-buddy snapshots, offline only."""
import unittest
from pathlib import Path
try:
    from lupa.lua51 import LuaRuntime
except ImportError:
    LuaRuntime = None

from . import test_camp_continuity as base
from . import test_camp_pantry as food
from . import test_guard_hunter as hunting
from team_capabilities.camp.buddy_camp_dispatch import DEFAULTS, _charcoal_retreat
from team_capabilities.expedition.buddy_gather import GatherQueue
from team_capabilities.camp.buddy_production_shift import Shift, isolated_tree
from .test_squad4_handoff_and_evening import sync_household


class Production(unittest.TestCase):
    def setUp(self):
        f = base.Continuity()
        f.setUp()
        self.c,self.s = f.case,f.s
        self.rows = self.s.team
        self.a = self.s.a
        self.w = self.rows["buddy1"]["observation"]
        self.s.o["places"]["buildings"].append(dict(prefab="firepit",status="observed",
                                                     id="building:42",x=2,z=1))

    def forest(self):
        a = self.a
        a["capabilities"].append("ignite_tree")
        a["equipment"]=[dict(prefab="torch",guid=7,usable=True,equipped=True,fuel_percent=.8),
                        dict(prefab="axe",guid=8,usable=True,tools=["CHOP"])]
        a["buddy"]["position"].update(x=60,z=0)
        a["buddy"]["inventory"].update(axe=1)
        tree = dict(guid=555,prefab="evergreen",x=66,z=0,distance=6,status="ignitable")
        a["camp_work"] = dict(available=True,trees=[tree],charcoal_scan_radius=8)
        return tree

    def test_only_one_native_ignition_then_wait_for_burnt_tree(self):
        tree = self.forest()
        self.assertEqual(self.c.plan()["buddy3"],dict(type="ignite_tree",tree_guid=555))
        self.assertEqual(self.c.native("buddy3"),("ignite_tree",dict(tree_guid=555)))
        r = self.rows["buddy3"]
        t = self.c.d.board("buddy3",r)["tasks"][0]
        self.c.d.accepted("buddy3",r,t,self.c.now)
        tree["status"] = "unsafe"
        self.assertIsNone(self.c.d.board("buddy3",r))
        tree["status"] = "ignitable"
        self.assertNotEqual(self.c.plan().get("buddy3",{}).get("type"),"ignite_tree")
        tree["status"] = "burning"
        self.assertEqual(self.c.plan()["buddy3"],dict(type="equip",prefab="axe"))
        self.a["equipment"][0]["equipped"] = False
        self.a["equipment"][1]["equipped"] = True
        self.assertNotIn("buddy3",self.c.plan())
        self.assertIn("buddy3",self.c.d.receivers)
        tree["status"] = "burnt"
        self.a["work_targets"] = [dict(tree,work="CHOP",products=["charcoal"],remaining=1)]
        self.assertEqual(self.c.plan()["buddy3"]["prefab"],"charcoal")

    def burning_forest(self):
        tree = self.forest()
        self.a["capabilities"].append("move")
        self.assertEqual(self.c.plan()["buddy3"]["type"], "ignite_tree")
        row = self.rows["buddy3"]
        self.c.d.accepted("buddy3", row, self.c.d.board("buddy3", row)["tasks"][0], self.c.now)
        tree.update(status="burning", distance=2)
        self.a["buddy"]["position"].update(x=64, z=0)
        return tree

    def test_retreat_before_swapping_torch_and_waiting_for_charcoal(self):
        tree = self.burning_forest()
        self.a["perception"]["points"] = [dict(x=x,z=0) for x in (62, 59, 60.5, 54)]
        self.assertEqual(self.c.plan()["buddy3"], dict(type="move_to", x=54, z=0, arrival_radius=1.5))
        self.assertEqual(self.c.native("buddy3")[0], "move")
        self.a["buddy"]["position"]["x"] = 60.5
        tree["distance"] = 5.5
        self.assertEqual(self.c.plan()["buddy3"]["type"],"move_to")
        self.a["buddy"]["position"]["x"] = 54
        tree["distance"] = 12
        self.assertEqual(self.c.plan()["buddy3"], dict(type="equip", prefab="axe"))
        self.a["equipment"][0]["equipped"] = False
        self.a["equipment"][1]["equipped"] = True
        self.assertNotIn("buddy3", self.c.plan())
        self.assertIn("buddy3", self.c.d.receivers)

    def test_retreat_respects_other_fires_failed_moves_and_denials(self):
        self.burning_forest()
        self.a["buddy"]["position"]["x"] = 61
        self.a["perception"].update(hazards=[dict(kind="fire", x=66, z=0, radius=6)],
                                    points=[dict(x=x,z=0) for x in (59.4, 59, 58.5, 58, 50)])
        self.assertEqual(self.c.plan()["buddy3"]["x"], 58)
        row = self.rows["buddy3"]
        task = self.c.d.board("buddy3", row)["tasks"][0]
        row["current_task_board"] = dict(tasks=[dict(task, status="failed")])
        self.assertEqual(self.c.plan()["buddy3"]["x"], 58.5)
        for denied in ("move", "move_to"):
            limits = dict(DEFAULTS, buddy3=[denied])
            self.assertEqual(self.c.plan(denied=limits)["buddy3"]["type"], "equip")

    def test_retreat_watch_radius_and_fallback_boundary(self):
        tree = self.burning_forest()
        for radius, distances, expected in (
            (8, (4.9, 5, 7.5, 9), 9),
            (8, (7.5, 9, 12), 12),
            (8, (7.6, 8, 9, 12, 14), 12),
            (8, (11.5, 12), 12),
            (8, (15.1, 16), None),
            (7, (6.5, 7), 7),
            (7, (6.6, 7), 7),
            (12, (8, 9), 9),
            ("invalid", (5, 8), None),
            (0, (5, 8), None),
            (None, (7.5, 8), 8),
        ):
            with self.subTest(radius=radius, distances=distances):
                self.a["camp_work"]["charcoal_scan_radius"] = radius
                self.a["perception"]["points"] = [dict(x=tree["x"]-d, z=0) for d in distances]
                step = _charcoal_retreat(self.a, [], set())
                if expected is None:
                    self.assertIsNone(step)
                else:
                    self.assertIsNotNone(step)
                    self.assertEqual(step["x"], tree["x"]-expected)

    def test_retreat_uses_surveyed_land_alongside_distant_walk_points(self):
        self.burning_forest()
        grid = self.a["perception"]
        grid.update(points=[dict(x=x, z=0) for x in (72, 48)], cell_size=4,
                    cells=[dict(gx=15, gz=1, land=True), dict(gx=14, gz=0, land=True)])
        # The 8-unit sample crosses the fire, and the 16-unit sample loses sight of it.
        self.assertEqual(self.c.plan()["buddy3"], dict(type="move_to", x=56, z=0, arrival_radius=1.5))
        grid["cells"][0]["walkable"] = False
        self.assertEqual(self.c.plan()["buddy3"], dict(type="move_to", x=56, z=0, arrival_radius=1.5))
        grid["cells"][1]["reachable"] = False
        self.assertIsNone(_charcoal_retreat(self.a, [], set()))

    def test_retreat_prefers_close_watch_until_another_tree_catches_fire(self):
        tree = self.burning_forest()
        near = dict(x=64, z=12)
        fallback = dict(x=51, z=0)
        self.a["perception"]["points"] = [dict(x=57, z=0), fallback, near]
        self.assertEqual(_charcoal_retreat(self.a, [], set()), dict(type="move_to", **near, arrival_radius=1.5))
        self.a["camp_work"]["trees"].append(dict(tree, guid=556, x=64, z=6, distance=6))
        self.assertEqual(_charcoal_retreat(self.a, [], set()), dict(type="move_to", **fallback, arrival_radius=1.5))

    def test_retreat_uses_adjacent_land_when_walk_points_are_empty(self):
        self.burning_forest()
        grid = self.a["perception"]
        grid.update(points=[], cell_size=4, cells=[dict(gx=16,gz=0,land=True),
                                                  dict(gx=15,gz=0,land=True)])
        self.assertEqual(self.c.plan()["buddy3"], dict(type="move_to",x=60,z=0,arrival_radius=1.5))
        grid["cells"][1]["land"] = False
        self.assertEqual(self.c.plan()["buddy3"]["type"], "equip")

    def test_respect_custom_denials_and_completed_pot(self):
        self.forest()
        deny=dict(DEFAULTS,buddy3=["ignite_tree"])
        self.assertNotEqual(self.c.plan(denied=deny).get("buddy3",{}).get("type"),"ignite_tree")
        self.s.o["places"]["buildings"].append(dict(prefab="cookpot",x=2,z=2))
        self.assertNotEqual(self.c.plan().get("buddy3",{}).get("type"),"ignite_tree")

    def test_no_ignition_in_camp_or_bad_conditions(self):
        t = self.forest()
        row = self.rows["buddy3"]
        self.assertTrue(isolated_tree(row))
        for obj,key,v in ((self.a["world"],"phase","dusk"),(self.a["world"],"israining",True),
                          (t,"status","unsafe"),(self.a["camp_work"],"charcoal_scan_radius",None),
                          (self.a["equipment"][0],"fuel_percent",.1),
                          (self.a["places"]["home"],"x",48),(self.a,"_team_claimed_guids",[555])):
            old = obj.get(key)
            obj[key]=v
            self.assertIsNone(isolated_tree(row),key)
            obj[key]=old
        self.a["camp_work"]["trees"].append(dict(t,x=67,guid=565))
        self.assertIsNone(isolated_tree(row))

    def test_logs_are_batched_with_actual_axe(self):
        self.s.tree(self.a)
        self.a["equipment"]=[dict(prefab="axe",guid=11,usable=True,equipped=True,tools=["CHOP"])]
        self.a["buddy"]["inventory"].update(axe=1)
        t = self.c.plan()["buddy3"]
        self.assertEqual((t["prefab"],t["count"],t["allow_search"]),("log",10,False))
        self.assertEqual(self.c.native("buddy3"),("work",dict(work="CHOP",target_guid=5)))

    def test_spider_scout_only_with_sister_and_no_hunger_emergency(self):
        self.w["buddy"]["inventory"].update(torch=1)
        self.w.update(sister_ready=True,sister_active=True)
        sync_household(self.rows)
        for r in self.rows.values():
            r["household"]["hunt_marks"] = [dict(kind="pond",x=22,z=0,age=0),
                                             dict(kind="spiderden",x=55,z=0,age=1)]
        def job():
            self.c.now+=5
            return self.c.d.plan(self.rows,self.c.now,DEFAULTS).get("buddy1",(None,{}))[1]
        self.assertEqual(job(),dict(type="move_to",x=48,z=0,arrival_radius=2))
        self.c.d.board("buddy1",self.rows["buddy1"])
        self.w["sister_ready"]=False
        self.assertNotEqual(job().get("x"),48)
        self.w["sister_ready"]=True
        self.rows["buddy4"]["observation"]["buddy"]["hunger"]=20
        self.assertNotEqual(job().get("x"),48)

    def test_surplus_grass_never_preempts_visible_logs_after_lab(self):
        self.s.tree(self.a)
        self.a["equipment"]=[dict(prefab="axe",guid=11,usable=True,tools=["CHOP"])]
        self.a["nearby"]=[dict(prefab="grass",kind="pick",product="cutgrass",guid=900,distance=1,x=-2,z=1)]
        self.a["buddy"]["inventory"].update(cutgrass=15)
        self.s.b["inventory"].update(cutgrass=40)
        r = self.rows["buddy3"]
        sync_household(self.rows)
        self.assertEqual(GatherQueue().offer(r,"buddy3",(),1,"cutgrass")["target"]["prefab"],"log")
        self.a["buddy"]["inventory"].update(cutgrass=1)
        self.assertEqual(GatherQueue().offer(r,"buddy3",(),1,"cutgrass")["target"]["prefab"],"cutgrass")
        r["_goal_queue"]={"建造":{"tent":{"状态":"备料","单项目估缺":{"cutgrass":1}}}}
        target=GatherQueue().offer(r,"buddy3",(),1,"cutgrass")["target"]
        self.assertEqual(target,dict(type="inventory",prefab="cutgrass",count=2,allow_search=False))

    def test_failed_woodcutter_is_replaced_and_world_reset_clears_failure(self):
        self.w["capabilities"].extend(["work","equip"])
        for o in (self.a,self.w):
            self.s.tree(o)
            o["buddy"]["inventory"].update(axe=1,torch=1)
            o["equipment"]=[dict(prefab="axe",guid=11,usable=True,tools=["CHOP"])]
        self.w["buddy"]["health"]=10
        self.assertEqual(self.c.plan()["buddy3"]["prefab"],"log")
        r=self.rows["buddy3"]
        task=self.c.d.board("buddy3",r)["tasks"][0]
        self.c.d.accepted("buddy3",r,task,self.c.now)
        r["current_task_board"]["tasks"]=[dict(task,status="blocked")]
        self.w["buddy"]["health"]=140
        self.c.now+=35
        self.assertEqual(self.c.plan()["buddy1"]["prefab"],"log")
        shift=self.c.d.projects.shift
        self.assertTrue(shift.skip("buddy3",r,"log"))
        shift.observe("next",{},100)
        self.assertFalse(shift.skip("buddy3",r,"log"))

    def test_known_empty_area_and_fresh_evidence(self):
        r = self.rows["buddy3"]
        sync_household(self.rows)
        r["household"]["blocked"]={"buddy3":["log"]}
        shift=Shift()
        self.assertTrue(shift.skip("buddy3",r,"log"))
        self.s.tree(self.a)
        self.assertFalse(shift.skip("buddy3",r,"log"))

    def test_armed_guard_prioritizes_recent_food_over_tallbird(self):
        f = hunting.GuardHunter()
        f.setUp()
        f.kit()
        f.hh["hunt_marks"]=[dict(kind="tallbird",age=1,x=-24,z=2),
                            dict(kind="frog",age=1,x=44,z=2)]
        t = f.patch()
        self.assertEqual(t["type"],"move_to")
        self.assertGreater(t["x"],0)

    def test_long_wood_batch_restarts_timeout_on_real_progress(self):
        shift=Shift()
        shift.observe("w",self.rows,1)
        row=self.rows["buddy3"]
        t=dict(id="logs",target=dict(type="inventory",prefab="log"),status="in_progress")
        row["current_task_board"]["tasks"]=[t]
        shift.accepted("buddy3",row,t,1)
        self.a["buddy"]["inventory"]["log"]=3
        shift.observe("w",self.rows,39)
        shift.observe("w",self.rows,57)
        self.assertFalse(shift.skip("buddy3",row,"log"))
        shift.observe("w",self.rows,87)
        self.assertTrue(shift.skip("buddy3",row,"log"))
        self.assertEqual(row["current_task_board"]["tasks"],[t])

    def test_healthy_worker_takes_over_after_miner_dies(self):
        self.a["buddy"]["dead"]=True
        self.a.pop("world")
        self.w["capabilities"].extend(["work","equip"])
        self.w["buddy"]["inventory"].update(axe=1,torch=1)
        self.s.tree(self.w)
        self.w["equipment"]=[dict(prefab="axe",guid=12,usable=True,tools=["CHOP"])]
        jobs = self.c.plan()
        self.assertNotIn("buddy3",jobs)
        self.assertEqual(jobs["buddy1"]["prefab"],"log")


@unittest.skipIf(LuaRuntime is None,"requires Lua 5.1 through lupa")
class NativeIgnition(unittest.TestCase):
    def test_companion_starting_inventory(self):
        LuaRuntime(unpack_returned_tuples=True).execute("dofile('tests/regression/starting_inventory.lua')")

    def test_farm_water_sources(self):
        lua = LuaRuntime(unpack_returned_tuples=True)
        lua.execute('package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path')
        lua.execute("dofile('tests/regression/pond_refill.lua')")

    def test_seed_breeding_and_camp_edge_grid(self):
        lua = LuaRuntime(unpack_returned_tuples=True)
        lua.execute('package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path')
        lua.execute("dofile('tests/regression/seed_breeding.lua')")

    def test_firepit_home_nursery_and_layout(self):
        for script in ("nursery", "duo_layout"):
            with self.subTest(script=script):
                LuaRuntime(unpack_returned_tuples=True).execute(f"dofile('tests/regression/{script}.lua')")

    def test_lab_packets_keep_submission_order_for_same_tick(self):
        lua=LuaRuntime(unpack_returned_tuples=True)
        lua.execute("""
            package.loaded.json={encode=function(t) return t.id end,decode=function(id) return {id=id} end}
            local jobs,seen={},{}
            TheWorld={DoTaskInTime=function(_,_,fn) table.insert(jobs,1,fn) end}
            dofile("team_capabilities/lab/engine.lua")
            local send
            send=LAB.deferred_channel(function(p)
                seen[#seen+1]=p.id
                if p.id==1 then send({id=4}) end
            end)
            local p={id=1}
            send(p)
            p.id=2
            send(p)
            send({id=3})
            assert(#jobs==1 and #seen==0)
            table.remove(jobs,1)()
            assert(table.concat(seen,",")=="1,2,3" and #jobs==1)
            table.remove(jobs,1)()
            assert(table.concat(seen,",")=="1,2,3,4" and #jobs==0)
        """)

    def test_guard_and_meal_including_full_pack(self):
        lua=LuaRuntime(unpack_returned_tuples=True)
        lua.execute("dofile('tests/regression/guard_and_meal.lua')")

    def test_rpc_frames_and_lease_recovery(self):
        lua=LuaRuntime(unpack_returned_tuples=True)
        lua.execute("dofile('tests/regression/reply_frames.lua')")

    def test_wicker_garden_and_native_book_receipts(self):
        lua=LuaRuntime(unpack_returned_tuples=True)
        lua.execute("dofile('tests/regression/wicker_garden.lua')")

    def test_sister_damage_observer(self):
        lua=LuaRuntime(unpack_returned_tuples=True)
        lua.execute("dofile('tests/regression/sister_observation.lua')")

    def test_torch_equip_and_darkness_reflex_share_one_item(self):
        lua=LuaRuntime(unpack_returned_tuples=True)
        lua.execute("dofile('tests/regression/torch_equip.lua')")

    def test_sleeping_tree_ignition(self):
        lua=LuaRuntime(unpack_returned_tuples=True)
        lua.execute("dofile('tests/regression/sleeping_tree.lua')")

    def test_walk_then_drop_trap_at_live_hole(self):
        lua=LuaRuntime(unpack_returned_tuples=True)
        lua.execute("dofile('tests/regression/rabbit_trap.lua')")

    def test_actor_rechecks_spread_after_equipping(self):
        lua=LuaRuntime(unpack_returned_tuples=True)
        lua.execute("""
        package.loaded.jev_companion_storage={}
        package.loaded.jev_home_farm={new=function() return {} end}
        package.loaded.jev_pond_fishing=package.loaded.jev_home_farm
        """)
        path=Path(__file__).resolve().parents[2]/"Fern-DST/mods/team_capabilities/scripts/jev_companion_actions.lua"
        lua.globals().package.path=path.parent.as_posix()+"/?.lua;"+lua.globals().package.path
        lua.globals().module=lua.execute(path.read_text("utf-8"))
        lua.execute("""
        local function unit(x,tag)
            return {x=x,components={},IsValid=function() return true end,
                    HasTag=function(_,name) return name==tag end}
        end
        local actor,tree=unit(0,"player"),unit(6)
        tree.GUID=555; tree.prefab="evergreen"
        tree.components.burnable={IsBurning=function() return false end}
        local near={tree,actor}
        local sent=0
        actor.components.inventory={GetEquippedItem=function() return {prefab="torch",components={}} end}
        actor.components.locomotor={PushAction=function(_,act) assert(act.op=="LIGHT");sent=sent+1 end}
        local G={Ents={[555]=tree},TheSim={FindEntities=function() return near end},
                 EQUIPSLOTS={HANDS="hands"},ACTIONS={LIGHT="LIGHT"},
                 BufferedAction=function(a,t,op) assert(a==actor and t==tree);return {op=op} end}
        local E={position=function(e) return e.x,0 end,distance=function(a,b) return math.abs(a.x-b.x) end}
        local action=module.new(G,E)
        assert(action.camp_work(actor,{tree}).charcoal_scan_radius==8)
        local function run() return action.start(actor,{op="ignite_tree",args={tree_guid=555}}, {}) end
        assert(run() and sent==1)
        near[3]=unit(7,"player")
        assert(not run())
        near[3]=unit(8,"structure")
        assert(not run())
        near[3]=unit(10)
        near[3].components.burnable={}
        assert(not run() and sent==1)
        -- The same engine scan runs during observation and immediately before LIGHT.
        actor.prefab="wendy";actor.userid="owner";actor._jev_companion_owner="owner"
        actor._jev_companion_slot={id="buddy1",host_manager=true}
        E.is_host_manager=function(a) return a==actor end
        G.TheWorld={state={season="autumn"}}
        near[3].prefab="evergreen"
        near[4]=unit(9);near[4].prefab="grass";near[4].components.burnable={}
        near[5]=unit(11);near[5].prefab="sapling";near[5].components.burnable={}
        assert(action.camp_work(actor,{tree}).trees[1].status=="ignitable")
        assert(run() and sent==2)
        near[6]=unit(9,"player")
        assert(not run())
        near[6]=unit(16,"structure")
        assert(not run())
        near[6]=unit(9);near[6].prefab="backpack";near[6].components.burnable={}
        assert(not run())
        near[6]=unit(9,"fire");near[6].prefab="evergreen"
        assert(not run())
        near[6]=nil
        G.TheWorld.state.season="summer"
        assert(not run())
        G.TheWorld.state.season="autumn"
        actor._jev_companion_slot.host_manager=false
        assert(not run() and sent==2)
        E.wicker_squad=true
        G.TheWorld.state.isnight=true
        for i,prefab in ipairs({"wendy","wickerbottom","winona","wathgrithr"}) do
            actor.prefab=prefab
            actor._jev_companion_slot={id="buddy"..i,host_manager=i==2}
            near[6]=nil
            assert(run() and sent==2+i)
            near[6]=unit(9,"player")
            assert(not run())
            near[6]=unit(17,"structure")
            assert(not run())
            near[6]=unit(10,"fire")
            assert(not run())
        end
        near[6]=nil
        G.TheWorld.state.isnight=false
        assert(run())
        G.TheWorld.state.israining=true
        assert(not run())
        """)


class Supply(unittest.TestCase):
    def test_late_hunter_and_guard_meet_before_half_hunger(self):
        f=food.Pantry()
        f.setUp()
        f.g["buddy"].update(hunger=95,hunger_max=150,position=dict(x=-40,z=0))
        f.a["buddy"]["position"]["x"]=120
        f.a["buddy"]["inventory"].update(drumstick=4,smallmeat=4)
        self.assertEqual({k:t["type"] for k,t in f.orders().items()},
                         {"buddy1":"return_home","buddy4":"return_home"})
        f.g["buddy"]["hunger"]=130
        self.assertEqual(f.orders(),{})

    def test_dead_teammate_has_no_world_but_dinner_continues(self):
        f=food.Pantry()
        f.setUp()
        f.a["buddy"]["inventory"]["froglegs"]=4
        f.w["buddy"]["dead"]=True
        f.w.pop("world")
        self.assertEqual(f.orders()["buddy1"]["target_buddy_id"],"buddy4")
