import math
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from test_companion import FakePeer, ImmediateWorker, state, TOKEN
from executor.companion_tasks import CompanionTasks, validate_board
from executor.companion_search import ResourceSearch
from executor.team_runner import CompanionAgent, _loose_ore, _resource_radius
from common.gather_chain import batch
from mcp_server.companion_bridge import CompanionBridge
from transport.http_bridge import BridgeError


def relocate(observed, x=0, z=0):
    observed["buddy"].update(position={"x": x, "z": z}, owner_distance=math.hypot(x, z))
    observed["version"] = observed.get("version", 0)+1
    gx, gz = math.floor(x/4+.5), math.floor(z/4+.5)
    observed["perception"] = {"cell_size": 4, "radius": 20, "resource_radius": 15, "hazards": [],
        "cells": [{"gx": gx+dx, "gz": gz+dz, "land": True} for dx in range(-4, 5) for dz in range(-4, 5)
                  if ((gx+dx)*4-x)**2+((gz+dz)*4-z)**2 <= 400],
        "points": [{"id": f"{gx+dx}:{gz+dz}", "x": (gx+dx)*4, "z": (gz+dz)*4}
                   for dx, dz in ((4, 0), (-4, 0), (0, 4), (0, -4), (2, 0), (-2, 0), (0, 2), (0, -2))]}


def observation():
    observed = state()["companion"]
    observed["capabilities"].append("search")
    observed.update(nearby=[], resources_complete=True)
    relocate(observed)
    return observed


def task(identity="grass", prefab="cutgrass", **fields):
    target = {"type": "inventory", "prefab": prefab, "count": 3}
    if "allow_search" in fields: target["allow_search"] = fields.pop("allow_search")
    return {"id": identity, "title": identity, "target": target, **fields}


def board(*tasks):
    return validate_board({"goal": "Gather resources", "reply": "我去找资源。", "tasks": list(tasks or [task()])}, 1)


class SurvivalDetours(unittest.TestCase):
    def runtime(self, *jobs, role="wickerbottom", auto=True):
        o = observation()
        o["buddy"].update(prefab=role, inventory={}, health=125, health_max=125)
        o["capabilities"] += ["combat", "visit_building", "home"]
        o.update(places=dict(home=dict(id="home:1", x=-14, z=0),
                             buildings=[dict(id="building:10", prefab="farm_plow",
                                             status="known", x=-15, z=0)]),
                 enemies=[dict(guid=33, prefab="frog", distance=4)], equipment=[])
        rt = CompanionTasks()
        rt.survival_autonomy = auto
        rt.adopt(board(*jobs), o)
        return rt, o

    def hunt(self, key, guid, *deps):
        return dict(id=key, title=key, depends_on=list(deps), target=dict(type="attack", target_guid=guid, count=1))

    def test_lost_prey_chain_without_fake_kill(self):
        for role in ("wendy", "wickerbottom", "wathgrithr", "wilson"):
            rt, o = self.runtime(self.hunt("spider", 11), self.hunt("frog1", 22, "spider"),
                                 self.hunt("frog2", 33, "frog1"), role=role)
            rt.defer_task("spider", "action_failed:enemy_unavailable")
            t, op, args = rt.next_action(o)
            self.assertEqual((op, args.get("target_guid")), ("attack", 33))
            self.assertFalse(rt.goals.records["spider"]["done"])
            self.assertFalse(rt.goals.records["frog1"]["done"])
            self.assertEqual(rt.plan["tasks"][2]["depends_on"], ["frog1"])

    def test_manual_attack_low_health_real_prerequisite_and_retreat(self):
        orders = self.hunt("spider", 11), self.hunt("frog2", 33, "spider")
        rt, o = self.runtime(*orders, auto=False)
        rt.defer_task("spider", "action_failed:enemy_unavailable")
        self.assertNotEqual(rt.next_action(o)[1], "attack")
        rt, o = self.runtime(*orders)
        o["buddy"]["health"] = 14
        self.assertEqual(rt.next_action(o)[2].get("reason"), "low_health_retreat")
        rt, o = self.runtime(task(), self.hunt("spider", 11, "grass"), orders[1])
        rt.defer_task("spider", "action_failed:enemy_unavailable")
        self.assertNotEqual(rt.next_action(o)[1], "attack")
        rt, o = self.runtime(*orders)
        rt.defer_task("spider", "low_health_retreat")
        self.assertNotEqual(rt.next_action(o)[1], "attack")

    def errand(self, **kw):
        back = dict(id="farm", title="farm", depends_on=["flowers"],
                    target=dict(type="visit_building", building_id="building:10"))
        return self.runtime(task("flowers", "petals", focus=True), back, **kw)

    def test_escape_between_successful_legs_releases_farm_not_distant_visit(self):
        for role in ("wendy", "wickerbottom", "wathgrithr", "wilson"):
            rt, o = self.errand(role=role)
            t, op, args = rt.next_action(o)
            self.assertEqual(op, "search")
            rt.note_action(t, op, args)
            rt.on_result(t["id"], dict(reason="search_leg_arrived", status="completed"), o)
            rt.view(dict(o, escape=dict(status="escaping", threat_prefab="spider")))
            self.assertEqual(rt.next_action(o)[1], "visit_building")
            self.assertFalse(rt.goals.records["flowers"]["done"])
            o["places"]["buildings"][0]["x"] = 113
            self.assertNotEqual(rt.next_action(o)[1], "visit_building")

    def test_direct_interruption_short_empty_run_and_manual_control(self):
        for auto, interrupted in ((False, True), (True, True), (True, False)):
            rt, o = self.errand(auto=auto)
            for i in range(1 if interrupted else 4):
                t, op, args = rt.next_action(o)
                self.assertEqual(op, "search")
                rt.note_action(t, op, args)
                action = (dict(reason="enemy_targeting", status="interrupted") if interrupted
                          else dict(reason="search_leg_arrived", status="completed"))
                rt.on_result(t["id"], action, o)
            self.assertEqual(rt.next_action(o)[1], "visit_building" if auto else "search")

    def test_return_after_collection_does_not_cut_between_two_live_dens(self):
        rt, o = self.errand()
        o["places"]["home"].update(x=-426, z=-94)
        o["places"]["buildings"][0].update(x=-423.5, z=-89.67)
        relocate(o, -324, -200)
        o["perception"]["pois"] = [
            dict(prefab="spiderden", x=-319, z=-193), dict(prefab="spiderden", x=-342, z=-190)]
        rt.defer_task("flowers", "optional_search_unsafe")
        task, op, step = rt.next_action(o)
        self.assertEqual((task["id"], op), ("farm", "search"))
        self.assertLess(step["x"], -324)
        self.assertLessEqual(step["z"], -200)
        self.assertFalse(rt.goals.records["flowers"]["done"])

    def test_hunt_with_first_target_gone_still_requires_real_loot(self):
        rt, o = self.runtime(self.hunt("frog1", 11), self.hunt("frog2", 33, "frog1"),
                             task("loot", "froglegs", depends_on=["frog1"]))
        t, op, args = rt.next_action(o)
        self.assertEqual((t["id"], op, args["target_guid"]), ("frog2", "attack", 33))
        self.assertNotIn("loot", rt.view(o)["execution_task_ids"])
        self.assertEqual(rt.view(o)["tasks"][1]["depends_on"], ["frog1"])


class SearchTasksTests(unittest.TestCase):
    def test_automatic_food_probe_does_not_restart_over_return_trip(self):
        for role, food in (("wickerbottom", "berries_juicy"), ("wathgrithr", "froglegs"),
                           ("wendy", "berries")):
            with self.subTest(role=role):
                o = observation()
                o["buddy"]["prefab"] = role
                clock = [0.]
                runtime = CompanionTasks(clock=lambda: clock[0])
                probe = dict(id="0_snack_probe", title="probe", priority=1, focus=True,
                             search_budget_seconds=14, search_budget_distance=60,
                             target=dict(type="explore", cells=5, stop_on_products=[food]))
                back = dict(id="back", title="back", priority=2, target=dict(type="move_to", x=-16, z=0))
                runtime.adopt(board(probe, back), o)
                first, op, args = runtime.next_action(o)
                self.assertEqual((first["id"], op), ("0_snack_probe", "search"))
                runtime.note_action(first, op, args)
                clock[0] = 14
                runtime.on_result(first["id"], dict(status="completed", reason="search_leg_arrived"), o)
                for moment in (15, 30, 65, 120):
                    clock[0] = moment
                    view = runtime.view(o)
                    self.assertEqual(view["execution_task_ids"], ["back"])
                    self.assertEqual(view["tasks"][0]["search_retry"]["attempt"], 1)
                    self.assertEqual(runtime.next_action(o)[0]["id"], "back")
                o["nearby"] = [dict(guid=42, prefab=food, product=food, distance=1, x=1, z=0)]
                o["version"] += 1
                seen = runtime.view(o)["tasks"][0]
                self.assertEqual((seen["status"], seen["found_product"]), ("done", food))

    def test_planned_product_survey_still_retries_after_cooldown(self):
        o = observation()
        clock = [0.]
        runtime = CompanionTasks(clock=lambda: clock[0])
        runtime.adopt(board(dict(id="scout", title="scout", search_budget_seconds=14,
                                 target=dict(type="explore", cells=5, stop_on_products=["berries"]))), o)
        runtime.note_action(*runtime.next_action(o))
        clock[0] = 14
        runtime.on_result("scout", dict(status="completed", reason="search_leg_arrived"), o)
        self.assertEqual(runtime.view(o)["tasks"][0]["blocked_reason"], "search_budget_exhausted")
        clock[0] = 30
        self.assertEqual(runtime.view(o)["tasks"][0]["search_retry"]["attempt"], 2)

    def test_carrot_search_keeps_budget_with_farm_waypoint_on_same_board(self):
        clock = [0.]
        o = observation()
        o["buddy"]["prefab"] = "wickerbottom"
        runtime = CompanionTasks(clock=lambda: clock[0])
        runtime.adopt(board(task("carrots", "carrot", priority=2, search_budget_seconds=20,
                                 search_budget_distance=60),
                            dict(id="farm", title="farm", priority=3,
                                 target=dict(type="move_to", x=80, z=0))), o)

        def farm_leg(*args, **kwargs):
            runtime.search.strategy = "waypoint"
            return dict(id="4:0", x=16, z=0)

        with patch.object(runtime.search, "select_waypoint", side_effect=farm_leg) as probe:
            for _ in range(5):
                chosen, op, args = runtime.next_action(o)
                if chosen["id"] == "farm":  # No next search leg fits the remaining budget.
                    break
                self.assertEqual((chosen["id"], op), ("carrots", "search"))
                runtime.note_action(chosen, op, args)
                self.assertNotEqual(runtime.search.inflight["strategy"], "waypoint")
                clock[0] += 4
                relocate(o, args["x"], args["z"])
                runtime.on_result("carrots", dict(status="completed", reason="search_leg_arrived"), o)
                if runtime.goals.records["carrots"]["blocked"]:
                    break
            self.assertTrue(probe.called)
            progress = runtime.goals.records["carrots"]
            self.assertGreater(progress["distance"], 0)
            self.assertEqual(progress["seconds"], clock[0])
            self.assertEqual(progress["blocked"], "search_budget_exhausted")
            self.assertEqual(runtime.next_action(o)[0]["id"], "farm")

    def test_outbound_review_after_fire_does_not_assume_arrival(self):
        for role in ("wickerbottom", "wathgrithr", "wendy"):
            with self.subTest(role=role):
                o = observation()
                relocate(o, -412, -92)
                o["buddy"].update(prefab=role, hunger=10)
                o["places"] = dict(home=dict(x=-426, z=-94))
                o["world"] = dict(day=1, phase="dusk", seconds_until_next_phase=19)
                job = dict(id="edge", title="scout", target=dict(type="move_to", x=-341, z=-150))
                runtime = CompanionTasks()
                runtime.adopt(board(job), o)
                runtime.search.watch_supply = True
                with patch.object(runtime.search, "select_waypoint", return_value=dict(id="-100:-26", x=-400, z=-104)):
                    chosen, op, args = runtime.next_action(o)
                    self.assertEqual((op, args["reason"]), ("needs_replan", "outbound_route_review"))
                    runtime.defer_task(chosen["id"], args["reason"])
                    view = runtime.view(o)["tasks"][0]
                    self.assertEqual(view["status"], "blocked")
                    self.assertTrue(view["route_review"]["late"])
                    self.assertTrue(view["route_review"]["short_food"])
                    runtime.adopt(board(task("nearby", "twigs", allow_search=False)), o)
                    self.assertEqual(runtime.goals.records["edge"]["blocked"], "outbound_route_review")
                    runtime.adopt(board(job), o)
                    self.assertEqual(runtime.next_action(o)[1], "search")
                    o["world"]["phase"] = "night"
                    self.assertEqual(runtime.next_action(o)[1], "needs_replan")
                    runtime.search.watch_supply = False
                    self.assertEqual(runtime.next_action(o)[1], "search")

    def test_trip_budget_uses_held_food_and_spares_inward_travel_and_local_picks(self):
        from executor.companion_tasks import _outbound_review
        o = observation()
        o["buddy"].update(hunger=12, inventory=dict(meatballs=1))
        o["places"] = dict(home=dict(x=0, z=0))
        o["world"] = dict(day=1, phase="day")
        relocate(o, 200, 0)
        ice = task("ice", "ice")
        self.assertIsNone(_outbound_review(ice, dict(x=184,z=0), o))
        self.assertIsNone(_outbound_review(ice, dict(x=202,z=0), o))
        step = dict(x=216, z=0)
        self.assertTrue(_outbound_review(ice, step, o)["short_food"])
        o["foods"] = [dict(prefab="meatballs", hunger_delta=62.5, sanity_delta=5, health_delta=3)]
        self.assertIsNone(_outbound_review(ice, step, o))
        o["foods"][0]["freshness"] = "spoiled"
        self.assertTrue(_outbound_review(ice, step, o)["short_food"])
        o["escape"] = dict(threat_prefab="hound")
        self.assertIsNone(_outbound_review(ice, step, o))

    def test_dusk_hunt_changes_landing_and_task_id_but_not_danger_area(self):
        from copy import deepcopy
        clock=[10.]
        o=observation()
        o.update(buddy_id="buddy4",world=dict(world_id="farm",day=12,phase="dusk",seconds_until_next_phase=150))
        o["buddy"].update(hunger=80,hunger_max=120)
        o["places"]=dict(home=dict(x=-426,z=-94))
        relocate(o,-334,-169)
        runtime=CompanionTasks(clock=lambda:clock[0])
        job=dict(id="spiders",title="南边",target=dict(type="move_to",x=-352,z=-200))
        runtime.adopt(board(job),o)
        runtime.search.autonomous_travel=True
        runtime.view(o)
        for x,z,status in [(-336,-184,"interrupted"),(-340,-176,"failed")]:
            runtime.note_action(job,"search",dict(point_id=f"{x}:{z}",x=x,z=z,products=[]))
            runtime.on_result(job["id"],dict(status=status,reason="enemy_targeting"),o)
            clock[0]+=5
        renamed=dict(id="pond",title="塘边",target=dict(type="move_to",x=-348,z=-200))
        runtime=deepcopy(runtime)
        runtime.adopt(dict(board(renamed),cancel_task_ids=["spiders"]),o)
        runtime.search.watch_supply=True
        with patch.object(runtime.search,"select_waypoint",return_value=dict(id="other",x=-328,z=-180)):
            self.assertEqual(runtime.next_action(o)[1:],("needs_replan",dict(reason="repeated_enemy_targeting")))
            self.assertEqual(runtime.search.goal_pressure(dict(x=-430,z=-91)),0)
            clock[0]+=46
            self.assertEqual(runtime.next_action(o)[1],"search")
            runtime.search.note_contested_goal(renamed["target"])
            o["buddy_id"]="buddy1"
            runtime.search.observe(o)
            self.assertEqual(runtime.search.goal_pressure(renamed["target"]),0)

    def test_pursuit_survives_new_board_but_not_expiry_or_world_change(self):
        from copy import deepcopy
        clock = [0.]
        o = observation()
        o.update(buddy_id="buddy4", world=dict(world_id="farm", day=7, phase="day"))
        relocate(o, -348, -172)
        runtime = CompanionTasks(clock=lambda: clock[0])
        first = task("return_with_meat")
        runtime.adopt(board(first), o)
        runtime.search.autonomous_travel = True
        runtime.view(o)
        runtime.note_action(first, "search", dict(point_id="-85:-43", x=-340, z=-172, products=[]))
        runtime.on_result(first["id"], dict(status="interrupted", reason="enemy_targeting"), o)
        # Later plans change task IDs and the server may rename the same tile.
        for t, name in [(4,"escape"), (48,"reach_pit"), (86,"return_portal")]:
            clock[0] = t
            runtime = deepcopy(runtime)
            runtime.adopt(board(task(name)), o)
            grid = o["perception"]
            for p in grid["points"]:
                if p["x"] == -340:
                    p["id"] = name
            search = runtime.search
            search.observe(o)
            self.assertEqual(search.summary()["pursuit_landings"], [dict(x=-340,z=-172)])
            _, offers, _ = search._offered_first_legs(grid["points"], 20, relax_recent=True)
            self.assertNotIn(name, offers)
            self.assertNotIn("-83:-43", offers)  # crossing the same gap
            self.assertIn("-87:-41", offers)
            step = search.select_waypoint(-332, -172, o)
            self.assertIsNotNone(step)
            self.assertNotEqual(step["z"], -172)
        search.autonomous_travel = False
        self.assertFalse(search._crosses_detour(dict(x=-340,z=-172)))
        search.autonomous_travel = True
        self.assertFalse(ResourceSearch(graph=search.graph).pursuits)
        relocate(o, -341, -172)
        search.observe(o)
        self.assertFalse(search._crosses_detour(dict(x=-349,z=-172)))
        clock[0] = 91
        self.assertNotIn("pursuit_landings", search.summary())
        self.assertFalse(search._crosses_detour(dict(x=-340,z=-172)))
        search.remember_pursuit(dict(x=-340,z=-172))
        o["world"]["world_id"] = "other"
        search.observe(o)
        self.assertFalse(search.pursuits)

    def test_pursuit_direct_short_move_avoids_renamed_landing(self):
        o = observation()
        o.update(world=dict(world_id="farm", day=7, phase="day"))
        o["capabilities"].append("move")
        t = dict(id="first", title="回家", target=dict(type="move_to",x=8,z=0))
        rt = CompanionTasks()
        rt.search.autonomous_travel = True
        rt.adopt(board(t),o)
        _, op, args = rt.next_action(o)
        self.assertEqual(op,"move")
        rt.note_action(t, op, args)
        rt.on_result("first",dict(status="interrupted",reason="enemy_targeting"), o)
        rt.adopt(board(dict(t,id="next")),o)
        _, op, args = rt.next_action(o)
        self.assertEqual(op,"search")
        self.assertNotEqual(args["z"],0)
        rt.note_action(t, op, args)
        rt.on_result("first",dict(status="interrupted",reason="fire_damage"), o)
        self.assertEqual(len(rt.search.pursuits),1)

    def test_outer_ring_pickup_chain_respects_quota_and_room_radius(self):
        o=observation()
        o["world"]={"phase":"day"}
        o["buddy"].update(free_slots=10,hunger=85,health=100,inventory={})
        o["nearby"]=[dict(guid=g,prefab="goldnugget",product="goldnugget",can_take=True,
                          kind="pickup",distance=x,x=x,z=0) for g,x in enumerate((17,19,20),1)]
        pos=o["buddy"]["position"]
        self.assertFalse(_loose_ore(o["nearby"][0],pos,_resource_radius(o)))
        o["perception"]["resource_radius"]=20
        self.assertTrue(all(_loose_ore(row,pos,_resource_radius(o)) for row in o["nearby"]))
        self.assertFalse(_loose_ore(dict(o["nearby"][0],x=21),pos,_resource_radius(o)))
        target=dict(type="inventory",prefab="goldnugget",count=2)
        self.assertEqual(batch(o,dict(target_guid=1),set(),target=target)["follow_guids"],[2])
        target["count"]=1
        self.assertNotIn("follow_guids",batch(o,dict(target_guid=1),set(),target=target))

    def test_clear_frontier_prefers_long_leg_but_keeps_short_passes(self):
        s=ResourceSearch()
        s.position=(0,0)
        s.fanout=s.quiet_scan=True
        legs={"near":dict(x=4,z=0),"far":dict(x=16,z=0)}
        costs=s._leg_costs(legs,[],products={"goldnugget"})
        self.assertLess(costs["far"],costs["near"])
        directed=s._leg_costs(legs,[],products={"goldnugget"},directed=True)
        self.assertEqual(directed["far"],directed["near"])
        self.assertIn("near",s._leg_costs({"near":legs["near"]},[],products={"goldnugget"}))

    def home_route(self, x, z):
        o=observation()
        o["capabilities"]+=["home","visit_building"]
        o["world"]=dict(world_id="pond",phase="day",day=4)
        home=dict(id="home",anchor_id="building:1",x=x,z=z)
        o["places"]=dict(home=home,buildings=[dict(id="building:1",x=x,z=z,status="known")])
        runtime=CompanionTasks()
        runtime.adopt(board(dict(id="back",title="回营",target=dict(type="return_home",home_id="home"))),o)
        return runtime,o

    def test_lost_building_leg_rechecks_nearby_connected_land(self):
        runtime,o = self.home_route(20, -12)
        grid = o["perception"]
        grid["points"] = [dict(id="lost",x=16,z=-8),dict(id="far",x=12,z=-8),dict(id="near",x=8,z=-4)]
        grid["cells"] = [dict(gx=i,gz=j,land=True) for i in range(6) for j in range(-3,1)]
        runtime.search.observe(o)
        runtime.search.last_leg_result = dict(point_id="lost", reason="search_point_unavailable")
        runtime.search.paused["lost"] = runtime.search.clock()+30
        self.assertEqual(runtime.next_action(o)[2].get("point_id"),"near")
        runtime.search.paused["near"] = runtime.search.clock()+30
        self.assertEqual(runtime.next_action(o)[2].get("point_id"),"far")

    def test_return_home_skirts_pond_when_forward_leg_crosses_water(self):
        runtime,o=self.home_route(-420,-132)
        relocate(o,-400,-63.63)
        grid=o["perception"]
        grid["pois"]=[dict(prefab="pond",x=-402.5,z=-69.8)]
        for cell in grid["cells"]:
            if (cell["gx"],cell["gz"])==(-100,-17):
                cell["land"]=False
        grid["points"]=[dict(id="south",x=-400,z=-72),dict(id="east",x=-392,z=-64),
                        dict(id="west",x=-404,z=-64)]
        item,op,args=runtime.next_action(o)
        self.assertEqual((op,args.get("point_id")),("search","east"))
        self.assertEqual(runtime.search.strategy,"waypoint")
        runtime.note_action(item,op,args)
        relocate(o,-392,-64)
        runtime.on_result("back",dict(status="completed",reason="search_leg_arrived"),o)
        self.assertLess(runtime.next_action(o)[2]["z"],-64)

    def test_day5_short_retrace_when_building_route_runs_out_of_offers(self):
        for case in ("clear","water","paused","hazard","night","stale","escape","unknown","pond"):
            with self.subTest(case=case):
                runtime,o=self.home_route(-433,-91)
                o["capabilities"].append("move")
                relocate(o,-408,-24)
                s=runtime.search
                s.observe(o)
                s.start_leg("food",dict(point_id="-102:-4",x=-408,z=-16,products=["berries"]))
                relocate(o,-408,-16)
                s.observe(o)
                s.result("completed","search_leg_arrived")
                relocate(o,-408,-8)
                grid=o["perception"]
                grid["points"]=[]
                if case=="water":
                    for c in grid["cells"]:
                        if (c["gx"],c["gz"])==(-102,-3): c["land"]=False
                if case=="unknown":
                    grid["cells"]=[c for c in grid["cells"] if (c["gx"],c["gz"])!=(-102,-3)]
                if case=="hazard": grid["hazards"]=[dict(prefab="hound")]
                if case=="night": o["world"]["phase"]="night"
                if case=="paused": s.paused["-102:-4"]=s.clock()+20
                if case=="escape": o["escape"]=True
                if case=="pond": grid["pois"]=[dict(prefab="pond",x=-408,z=-15)]
                if case=="stale": s.recent_points.clear()
                item,op,args=runtime.next_action(o)
                if case=="clear":
                    self.assertEqual((op,args),("move",dict(x=-408,z=-16)))
                    runtime.note_action(item,op,args)
                    self.assertEqual(runtime.next_action(o)[1],"needs_replan")
                else:
                    self.assertEqual(op,"needs_replan")

    def test_day12_hungry_dusk_return_without_offered_points(self):
        for case in ("dry","water","unknown","night","blocked","targeted","hazards","escape","outbound"):
            with self.subTest(case=case):
                runtime,o=self.home_route(-430.33,-91.5)
                o["capabilities"].append("move")
                o["buddy"].update(hunger=0,hunger_max=120)
                o["world"]["phase"]="dusk"
                relocate(o,-499.6,18.34)
                o["enemies"]=[dict(prefab="crow",hostile=False)]
                grid=o["perception"]
                grid["points"]=[]
                grid["cells"]=[dict(gx=-125,gz=k,land=True) for k in (5,4,3)]
                if case=="water": grid["cells"][1]["land"]=False
                if case=="unknown": del grid["cells"][1]
                if case=="night": o["world"]["phase"]="night"
                if case=="blocked": runtime.search.paused["-125:4"]=runtime.search.clock()+20
                if case=="targeted": o["enemies"][0]["targeting_buddy"]=True
                if case=="hazards": grid["hazards"]=[dict(prefab="hound")]
                if case=="escape": o["escape"]=True
                if case=="outbound":
                    self.assertFalse(runtime.search.hungry_return(-529.8,49,o))
                    continue
                item,op,args=runtime.next_action(o)
                if case=="dry":
                    self.assertEqual((op,args),("move",dict(x=-500,z=12)))
                    runtime.note_action(item,op,args)
                    self.assertEqual(runtime.next_action(o)[1],"needs_replan")
                else:
                    self.assertEqual(op,"needs_replan")

    def test_day12_unconfirmed_firepit_is_a_bearing_not_an_arrival(self):
        pit=dict(id="building:108785",prefab="firepit",x=-430.33,z=-91.5,status="unconfirmed")
        for kind in ("visit_building","move_to"):
            with self.subTest(kind=kind):
                o=observation()
                o["capabilities"]+=["move","visit_building"]
                o["world"]=dict(world_id="farm",day=12,phase="dusk")
                o["buddy"].update(hunger=0,hunger_max=120)
                o["places"]=dict(buildings=[pit])
                relocate(o,-499.6,18.34)
                o["perception"]["points"]=[]
                target=(dict(type=kind,building_id=pit["id"]) if kind=="visit_building" else
                        dict(type=kind,x=pit["x"],z=pit["z"],arrival_radius=3))
                runtime=CompanionTasks()
                runtime.adopt(board(dict(id="back",title="回到火坑",target=target)),o)
                task,op,args=runtime.next_action(o)
                self.assertEqual(op,"move")
                self.assertLessEqual(math.hypot(args["x"]+499.6,args["z"]-18.34),8)
                self.assertLess(math.hypot(args["x"]-pit["x"],args["z"]-pit["z"]),128)
                self.assertNotEqual(task["status"],"done")
                runtime.search.autonomous_travel=True
                runtime.note_action(task,op,args)
                runtime.on_result("back",dict(status="interrupted",reason="enemy_targeting"),o)
                self.assertIn((args["x"],args["z"]),runtime.search.pursuits)

    def test_crosses_water_ignores_origin_shoreline_cell(self):
        runtime,o=self.home_route(-420,-132)
        relocate(o,-400,-64)
        for cell in o["perception"]["cells"]:
            if (cell["gx"],cell["gz"])==(-100,-16):
                cell["land"]=False
        o["perception"]["points"]=[dict(id="west",x=-408,z=-64)]
        item,op,args=runtime.next_action(o)
        self.assertEqual((op,args.get("point_id")),("search","west"))
        self.assertFalse(runtime.search._crosses_water(-408,-64))
        # Leaving a shoreline cell must not allow crossing a second water cell.
        runtime.search.cells[(-101,-16)]["land"]=False
        self.assertTrue(runtime.search._crosses_water(-408,-64))

    def test_building_detour_does_not_reverse_or_retry_recent_legs(self):
        runtime,o=self.home_route(0,-100)
        o["perception"]["points"]=[dict(id="2:0",x=8,z=0)]
        item,op,args=runtime.next_action(o)
        self.assertEqual((op,args.get("point_id")),("search","2:0"))
        runtime.note_action(item,op,args)
        relocate(o,8,0)
        o["perception"]["points"]=[dict(id="renamed",x=0,z=0)]
        runtime.on_result("back",dict(status="completed",reason="search_leg_arrived"),o)
        blocked=("needs_replan",dict(reason="no_safe_building_waypoint"))
        self.assertEqual(runtime.next_action(o)[1:],blocked)
        relocate(o)
        o["perception"]["points"]=[dict(id="2:0",x=8,z=0)]
        self.assertEqual(runtime.next_action(o)[1:],blocked)

    def test_building_detour_stops_after_two_sideways_legs(self):
        runtime,o=self.home_route(0,-100)
        for x in (8,16):
            o["perception"]["points"]=[dict(id=f"{x//4}:0",x=x,z=0)]
            item,op,args=runtime.next_action(o)
            self.assertEqual(op,"search")
            runtime.note_action(item,op,args)
            relocate(o,x,0)
            runtime.on_result("back",dict(status="completed",reason="search_leg_arrived"),o)
        o["perception"]["points"]=[dict(id="6:0",x=24,z=0)]
        self.assertEqual(runtime.next_action(o)[1:],
                         ("needs_replan",dict(reason="no_safe_building_waypoint")))
        o["perception"]["points"].append(dict(id="4:-2",x=16,z=-8))
        self.assertEqual(runtime.next_action(o)[2].get("point_id"),"4:-2")

    def test_building_detour_requires_safe_unpaused_land(self):
        for case in ("escape","hazard","paused","water","shore"):
            with self.subTest(case=case):
                runtime,o=self.home_route(0,-12 if case=="shore" else -100)
                grid=o["perception"]
                grid["points"]=[dict(id="2:0",x=8,z=0)]
                if case=="escape":
                    o["escape"]=True
                elif case=="hazard":
                    grid["hazards"]=[dict(prefab="hound")]
                elif case=="paused":
                    runtime.search.paused["2:0"]=runtime.clock()+30
                else:
                    water=(0,-3) if case=="shore" else (1,0)
                    for cell in grid["cells"]:
                        if (cell["gx"],cell["gz"])==water:
                            cell["land"]=False
                o["version"]+=1
                self.assertEqual(runtime.next_action(o)[1:],
                                 ("needs_replan",dict(reason="no_safe_building_waypoint")))

    def test_stuck_collect_leaves_the_bank_before_repeating(self):
        o=observation()
        o["perception"]["pois"]=[dict(prefab="pond",x=-3,z=1)]
        o["capabilities"].append("move")
        o["nearby"]=[dict(guid=9,product="cutgrass",distance=5,x=-5,z=0)]
        runtime=CompanionTasks()
        runtime.adopt(board(),o)
        for _ in range(2):
            item,op,args=runtime.next_action(o)
            self.assertEqual(op,"collect")
            runtime.note_action(item,op,args)
            runtime.on_result(item["id"],dict(status="failed",reason="action_timeout"),o)
        _,op,args=runtime.next_action(o)
        self.assertEqual((op,args),("move",dict(x=8,z=0)))
        relocate(o,x=8)
        runtime.view(o)
        self.assertFalse(runtime.search.retry_deferred("@gather"))

    def test_stalled_portal_visit_steps_sideways_then_yields(self):
        o=observation()
        s=ResourceSearch()
        s.observe(o)
        target=dict(type="visit_building",building_id="portal")
        for x,z in [(-8,0),(-16,0)]:
            s.start_leg("visit",dict(point_id=str(x),x=x,z=z,products=[]),target=target)
            s.result("completed","search_leg_timeout")
        self.assertTrue(s.building_stuck())
        for _ in range(2):
            leg=s.building_exit(-500,0,o)
            self.assertNotEqual(leg["z"],0)
            s.start_leg("visit",dict(point_id=leg["id"],x=leg["x"],z=leg["z"],products=[]),target=target)
            s.result("completed","search_leg_timeout")
        self.assertIsNone(s.building_exit(-500,0,o))
        relocate(o,z=8)
        s.observe(o)
        self.assertFalse(s.building_stuck())

    def test_avoid_clockwork_corridor_until_clear_even_after_task_change(self):
        now=[0]
        search=ResourceSearch(clock=lambda:now[0])
        o=observation()
        o["buddy_id"]="buddy2"
        o["escape"]=dict(threat_prefab="knight")
        o["perception"]["hazards"]=[dict(prefab="knight",x=12,z=0,radius=8)]
        search.observe(o)
        o.pop("escape")
        relocate(o)
        search.observe(o)
        _,legs,_=search._offered_first_legs(o["perception"]["points"],20,relax_recent=True)
        self.assertNotIn("4:0", legs)
        self.assertIn("0:4",legs)
        self.assertFalse(search._crosses_detour(dict(x=-8,z=0)))
        self.assertTrue(search._crosses_detour(dict(x=28,z=0)))
        other=ResourceSearch(graph=search.graph)
        other.observe(o)
        self.assertFalse(other._crosses_detour(dict(x=16,z=0)))
        now[0]=60
        search.observe(o)
        self.assertFalse(search._crosses_detour(dict(x=16,z=0)))

    def test_bishop_sighting_prevents_reentry_before_and_after_target_lock(self):
        now=[0]
        search=ResourceSearch(clock=lambda:now[0])
        o=observation()
        o["perception"]["hazards"]=[dict(prefab="bishop",x=19,z=0,radius=18)]
        search.observe(o)
        self.assertTrue(search._crosses_detour(dict(x=8,z=0)))
        self.assertFalse(search._crosses_detour(dict(x=-12,z=0)))
        self.assertIn((9,0),search.detour_cells)
        now[0]=10
        o["escape"]=dict(threat_prefab="rook")
        o["perception"]["hazards"]=[dict(prefab="rook",x=-12,z=0,radius=8)]
        search.observe(o)
        o.pop("escape")
        o["perception"]["hazards"]=[]
        now[0]=60
        search.observe(o)
        self.assertFalse(search._crosses_detour(dict(x=-12,z=0)))
        self.assertTrue(search._crosses_detour(dict(x=8,z=0)))
        now[0]=91
        search.observe(o)
        self.assertFalse(search.detours)

    def test_repeated_grass_sighting_with_no_pickup_skips_landing(self):
        search = ResourceSearch(clock=lambda:100)
        search.observe(observation())
        search.watch_supply = True
        search.strategy = "known_source"
        for i in range(2):
            search.start_leg("grass", dict(x=4, z=0, point_id="1:0", products=["cutgrass"]),
                             target=task()["target"])
            search.position = (.28*i, 0)
            search.result("completed", "resource_found")
        self.assertEqual(search.last_leg_result["decision"], "change_source")
        self.assertEqual(search.paused["1:0"], 120)

    def test_clockwork_buffer_allows_exiting_and_clears_on_world_change(self):
        search=ResourceSearch()
        o=observation()
        o["escape"]=dict(threat_prefab="rook")
        o["perception"]["hazards"]=[dict(prefab="rook",x=4,z=0,radius=8)]
        search.observe(o)
        self.assertTrue(search._crosses_detour(dict(x=16,z=0)))
        self.assertFalse(search._crosses_detour(dict(x=0,z=16)))
        o.pop("escape")
        o["world"]={"world_id":"other"}
        relocate(o)
        search.observe(o)
        self.assertFalse(search.detours)

    def test_empty_local_resources_search_but_an_explicit_local_only_goal_does_not(self):
        observed = observation();runtime = CompanionTasks();runtime.adopt(board(), observed)
        selected, op, args = runtime.next_action(observed)
        self.assertEqual((selected["id"], op, args["products"]), ("grass", "search", ["cutgrass"]))
        self.assertIn(args["point_id"], {p["id"] for p in observed["perception"]["points"]})
        runtime = CompanionTasks();runtime.adopt(board(task(allow_search=False)), observed)
        self.assertEqual(runtime.next_action(observed)[1], "blocked")

    def test_work_target_does_not_make_hand_gathered_tool_materials_require_a_tool(self):
        for product, prefab, action in (("twigs", "twiggytree", "CHOP"), ("flint", "rock1", "MINE")):
            with self.subTest(product=product):
                observed = observation()
                observed["capabilities"] += ["work", "equip"]
                observed["work_targets"] = [
                    {"guid": 100, "prefab": prefab, "work": action, "products": [product], "distance": 2}
                ]
                runtime = CompanionTasks()
                runtime.adopt(board(task(product, product, focus=True)), observed)

                selected, op, args = runtime.next_action(observed)
                self.assertEqual((selected["id"], op, args["products"]), (product, "search", [product]))

                local = CompanionTasks()
                local.adopt(board(task(product, product, allow_search=False)), observed)
                self.assertEqual(local.next_action(observed)[1], "blocked")

                observed["nearby"] = [{"guid": 101, "product": product, "distance": 1}]
                self.assertEqual(runtime.next_action(observed)[1:], ("collect", {"target_guid": 101}))

    def test_real_travel_is_charged_and_failed_points_are_not_immediately_retried(self):
        clock = [0.];observed = observation();runtime = CompanionTasks(clock=lambda: clock[0]);runtime.adopt(board(), observed)
        selected, op, args = runtime.next_action(observed);runtime.note_action(selected, op, args)
        clock[0] = 2;relocate(observed, 4, 0)
        self.assertTrue(runtime.on_result(selected["id"], {"status": "failed", "reason": "action_timeout"}, observed))
        self.assertEqual(runtime.goals.records["grass"]["distance"], 4)
        self.assertEqual(runtime.goals.records["grass"]["seconds"], 2)
        next_args = runtime.next_action(observed)[2]
        self.assertNotEqual(args["point_id"], next_args["point_id"])

    def test_product_survey_counts_waypoints_in_search_budget(self):
        clock = [0.]
        observed = observation()
        runtime = CompanionTasks(clock=lambda: clock[0])
        runtime.adopt(board(dict(id="food", title="food", search_budget_distance=12,
            target=dict(type="explore", cells=4, stop_on_products=["froglegs"]))), observed)
        selected, op, args = runtime.next_action(observed)
        self.assertEqual(op, "search")
        runtime.search.strategy = "waypoint"
        runtime.note_action(selected, op, args)
        clock[0] = 3
        # Travel through previously mapped ground, with no survey gain.
        observed["buddy"]["position"] = {"x":12,"z":0}
        observed["version"] += 1
        runtime.on_result("food", {"status":"completed","reason":"search_leg_arrived"}, observed)
        record = runtime.goals.records["food"]
        self.assertEqual((record["distance"], record["seconds"]), (12, 3))
        self.assertEqual(record["blocked"], "search_budget_exhausted")

    def test_focus_scope_excludes_unrelated_opportunistic_resources(self):
        observed = observation()
        observed["nearby"] = [{"guid": 9, "prefab": "sapling", "product": "twigs", "distance": 1, "x": 1, "z": 0}]
        runtime = CompanionTasks();runtime.adopt(board(task(focus=True, priority=1), task("twigs", "twigs", priority=3)), observed)
        selected, op, args = runtime.next_action(observed)
        self.assertEqual((selected["id"], op, args["products"]), ("grass", "search", ["cutgrass"]))
        runtime = CompanionTasks();runtime.adopt(board(task(priority=1), task("twigs", "twigs", priority=3)), observed)
        self.assertEqual(runtime.next_action(observed)[0]["id"], "twigs")
        self.assertEqual(runtime.next_action(observed)[1], "collect")

    def test_budget_cooldown_recovers_without_forgetting_explored_cells(self):
        clock = [0.];observed = observation();runtime = CompanionTasks(clock=lambda: clock[0])
        runtime.adopt(board(task(search_budget_seconds=10)), observed)
        selected, op, args = runtime.next_action(observed);runtime.note_action(selected, op, args)
        clock[0] = 10.1;relocate(observed, 8, 0)
        runtime.on_result("grass", {"status": "completed", "reason": "search_leg_timeout"}, observed)
        self.assertEqual(runtime.next_action(observed)[1], "idle")
        before = runtime.search.summary()["observed_cells"]
        clock[0] = 26
        self.assertEqual(runtime.next_action(observed)[1], "search")
        self.assertGreaterEqual(runtime.search.summary()["observed_cells"], before)
        self.assertGreater(runtime.goals.records["grass"]["attempt"], 1)

    def test_deferred_focus_resumes_when_a_fresh_resource_is_observed(self):
        observed = observation()
        runtime = CompanionTasks()
        runtime.adopt(board(task("flint", "flint", focus=True), task()), observed)
        runtime.defer_task("flint", "no_safe_unsearched_frontier")
        observed["perception"]["points"] = []
        observed["nearby"] = [{"guid": 9, "product": "cutgrass", "distance": 1, "x": 1, "z": 0}]
        self.assertEqual(runtime.next_action(observed)[0]["id"], "grass")
        observed["nearby"].append({"guid": 10, "product": "flint", "distance": 2, "x": 2, "z": 0})
        selected, op, args = runtime.next_action(observed)
        self.assertEqual((selected["id"], op, args), ("flint", "collect", {"target_guid": 10}))

    def test_fresh_resource_releases_a_search_budget_without_waiting_for_cooldown(self):
        observed = observation();runtime = CompanionTasks();runtime.adopt(board(), observed)
        runtime.goals.suspend_search("grass")
        observed["nearby"] = [{"guid": 9, "product": "cutgrass", "distance": 1, "x": 1, "z": 0}]
        self.assertEqual(runtime.next_action(observed)[1], "collect")

    def test_known_source_then_room_prior_then_nearest_unexplored_edge(self):
        observed = observation()
        perception = observed["perception"]
        perception["cells"] = [
            {"gx": x, "gz": z, "land": True, "room_type": "BGGrass" if x < 0 else "BGDirt"}
            for x in range(-4, 3) for z in range(-3, 4)
        ]
        perception["points"] = [
            {"id": "2:0", "x": 8, "z": 0}, {"id": "-4:0", "x": -16, "z": 0},
        ]
        observed["nearby"] = [{"guid": 7, "product": "cutgrass", "x": 8, "z": 0}]
        search = ResourceSearch()
        self.assertEqual(search.select("cutgrass", observed)["id"], "2:0")
        self.assertEqual(search.strategy, "known_source")
        observed["nearby"] = []
        self.assertEqual(search.select("cutgrass", observed)["id"], "-4:0")
        self.assertEqual(search.strategy, "room_prior")
        self.assertEqual(search.select("seeds", observed)["id"], "2:0")
        self.assertEqual(search.strategy, "unknown_frontier")

    def test_opening_bearing_expires_on_day_four(self):
        observed = observation()
        observed.update(buddy_id="buddy1", world=dict(day=3, phase="day", season="autumn"))
        search = ResourceSearch()
        search.observe(observed)
        self.assertEqual(search.bearing, (1.0, 0.0))
        observed["world"]["day"] = 4
        observed["version"] += 1
        search.observe(observed)
        self.assertIsNone(search.bearing)

    def test_miner_uses_distant_known_rocky_frontier_only_on_connected_land(self):
        for blocked, room, want in [(False, "Rocky", "east"), (True, "Rocky", "west"),
                                    (False, "TallbirdNests", "west")]:
            observed = observation()
            observed["enemies"] = []
            observed["equipment"] = [dict(usable=True,tools=["MINE"])]
            grid=observed["perception"]
            grid["cells"]=[dict(gx=x,gz=0,land=not (x==10 and blocked),
                                 node_id="belt" if x>=85 else "plain",
                                 room_type=room if x>=85 else "BGGrass") for x in range(-2,89)]
            grid["points"]=[dict(id="east",x=16,z=0),dict(id="west",x=-8,z=0)]
            search=ResourceSearch()
            search.observe(observed)
            search.graph.nodes["belt"]["products"].add("rocks")
            self.assertEqual(search.select("rocks",observed)["id"],want,(blocked,room))

    def test_mining_priors_require_usable_tool_but_loose_flint_does_not(self):
        observed = observation()
        observed["perception"]["cells"] = [
            {"gx": x, "gz": 0, "land": True, "room_type": "BGDirt" if x < 0 else "BGImpassable"}
            for x in range(-4, 3)
        ]
        observed["perception"]["points"] = [
            {"id": "2:0", "x": 8, "z": 0}, {"id": "-4:0", "x": -16, "z": 0},
        ]
        search = ResourceSearch()
        self.assertEqual(search.select("flint", observed)["id"], "2:0")
        observed["equipment"] = [{"usable": True, "tools": ["MINE"]}]
        self.assertEqual(search.select("flint", observed)["id"], "-4:0")
        observed["equipment"] = []
        observed["perception"]["cells"][0]["room_type"] = "BGGrass"
        self.assertEqual(search.select("flint", observed)["id"], "-4:0")

    def test_remembered_work_target_requires_the_matching_tool(self):
        observed = observation()
        observed["perception"]["points"] = [{"id": "4:0", "x": 16, "z": 0}]
        observed["work_targets"] = [
            {"guid": 8, "work": "MINE", "products": ["flint"], "x": 16, "z": 0},
        ]
        search = ResourceSearch()
        search.observe(observed)
        observed["work_targets"] = []
        search.select("flint", observed)
        self.assertEqual(search.strategy, "unknown_frontier")
        observed["equipment"] = [{"usable": True, "tools": ["MINE"]}]
        search.select("flint", observed)
        self.assertEqual(search.strategy, "known_source")

    def test_known_land_can_lead_back_to_a_frontier_via_a_short_leg(self):
        observed = observation()
        perception = observed["perception"]
        perception["cells"] = [
            {"gx": x, "gz": z, "land": (z == 0 and -6 <= x <= 1) or (x == -6 and 0 <= z <= 5)}
            for x in range(-8, 6) for z in range(-5, 6)
        ]
        perception["points"] = [
            {"id": "1:0", "x": 4, "z": 0},
            {"id": "-2:0", "x": -8, "z": 0},
        ]
        clock = [0.]
        search = ResourceSearch(clock=lambda: clock[0])
        selected = search.select("flint", observed)
        self.assertEqual(selected["id"], "-2:0")
        self.assertIsNone(search.select("flint", observed, max_distance=7))
        search.start_leg("flint", {"point_id": selected["id"]})
        search.result("completed", "search_leg_arrived")
        self.assertIsNone(search.select("flint", observed))  # Avoid a repeated directed leg.
        clock[0] = 31
        self.assertEqual(search.select("flint", observed)["id"], "-2:0")

        barrier = next(cell for cell in perception["cells"] if (cell["gx"], cell["gz"]) == (-4, 0))
        barrier["land"] = False
        self.assertIsNone(search.select("flint", observed))  # The known route is disconnected.

    def test_remaining_distance_budget_limits_the_next_leg(self):
        observed = observation();runtime = CompanionTasks();runtime.adopt(board(task(search_budget_distance=8)), observed)
        _, op, args = runtime.next_action(observed)
        self.assertEqual(op, "search")
        self.assertLessEqual(math.hypot(args["x"], args["z"]), 8)
        runtime.goals.records["grass"]["distance"] = 7
        self.assertEqual(runtime.next_action(observed)[1], "idle")
        self.assertEqual(runtime.goals.records["grass"]["blocked"], "search_budget_exhausted")

    def test_incomplete_or_old_observations_do_not_erase_resource_memory(self):
        observed = observation();memory = ResourceSearch()
        observed["nearby"] = [{"guid": 9, "product": "cutgrass", "distance": 1, "x": 1, "z": 0}]
        memory.observe(observed)
        observed.update(nearby=[], resources_complete=False);memory.observe(observed)
        self.assertTrue(memory.sources[9]["available"])
        old = {**observed, "version": 0, "resources_complete": True};memory.observe(old)
        self.assertTrue(memory.sources[9]["available"])
        observed["resources_complete"] = True;memory.observe(observed)
        self.assertFalse(memory.sources[9]["available"])

    def test_only_offered_search_points_and_bounded_deadlines_can_cross_the_mcp_boundary(self):
        bridge = CompanionBridge(TOKEN, clock=lambda: 0);data = state();data["companion"] = observation()
        bridge.exchange({"token": TOKEN, "session_id": "local", "sequence": 1, "state": data})
        args = {"point_id": "4:0", "x": 16, "z": 0, "products": ["cutgrass"], "timeout_seconds": 8}
        for invalid in ({**args, "x": 999}, {**args, "point_id": "unknown"}, {**args, "timeout_seconds": 30}):
            with self.assertRaises(BridgeError): bridge.action("search", bridge.observe()["observation_id"], invalid)
        self.assertEqual(bridge.action("search", bridge.observe()["observation_id"], args)["status"], "queued")


class SearchPeer(FakePeer):
    def __init__(self):
        super().__init__();self.state["companion"] = observation();self.exchange()
    async def call_tool(self, name, args):
        if name != "buddy_action" or args["op"] not in {"search", "collect"}:
            return await super().call_tool(name, args)
        self.calls.append((name, args));record = self.bridge.action(**args)
        observed = self.state["companion"]
        if args["op"] == "search":
            relocate(observed, 8, 0)  # Resource discovered before the requested endpoint.
            observed["nearby"] = [{"guid": 99+i, "prefab": "grass", "product": "cutgrass", "kind": "pick", "distance": 1,
                                    "x": 9+i, "z": 0} for i in range(3)]
            reason = "resource_found"
        else:
            row = next(r for r in observed["nearby"] if r["guid"] == args["args"]["target_guid"])
            observed["buddy"]["inventory"][row["product"]] = observed["buddy"]["inventory"].get(row["product"], 0)+1
            observed["nearby"].remove(row);observed["version"] += 1;reason = "inventory_increased"
        self.exchange([{"id": record["id"], "revision": 1, "status": "completed", "reason": reason}])
        return SimpleNamespace(is_error=False, structured_content=record)


class SearchAgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_empty_area_search_discover_collect_and_return_without_per_step_model_calls(self):
        peer = SearchPeer();contexts = []
        def planner(context, *_):
            contexts.append(context)
            if len(contexts) == 1:
                result = board(task(), {"id": "back", "title": "Return", "depends_on": ["grass"], "target": {"type": "return_owner"}})
                return result
            return {"kind": "agent_reply", "outcome": "completed", "reply": "找到了草，已收集并回来。", "evidence": "背包三根草，离主人两单位。"}
        with patch("executor.team_runner.ThreadPoolExecutor", ImmediateWorker):
            agent = CompanionAgent(peer, planner, execute=True)
        try:
            for _ in range(20): await agent.cycle()
            ops = [a["op"] for name, a in peer.calls if name == "buddy_action"]
            self.assertEqual(ops, ["search", "collect", "collect", "collect", "follow"])
            self.assertEqual(len(contexts), 2)
            self.assertEqual(peer.state["companion"]["buddy"]["inventory"]["cutgrass"], 3)
            self.assertGreater(contexts[-1]["current_task_board"]["search_memory"]["observed_cells"], 0)
            self.assertTrue(any(row["finish"] for row in peer.bridge.feedback.values()))
        finally: await agent.close()

    async def test_new_message_pauses_search_accounting_without_discarding_actor_memory(self):
        peer = SearchPeer()
        with patch("executor.team_runner.ThreadPoolExecutor", ImmediateWorker):
            agent = CompanionAgent(peer, lambda *_: board(), execute=True)
        try:
            await agent.cycle();await agent.cycle()
            memory = agent.tasks.search
            self.assertTrue(agent.tasks.goals.navigation)
            peer.state["control"]["revision"] = 2;peer.state["companion"]["revision"] = 2
            peer.state["control"]["messages"].append({"id": 2, "text": "先停一下"})
            await agent.cycle()
            self.assertFalse(agent.tasks.goals.navigation)
            self.assertIsNone(agent.tasks.search.inflight)
            self.assertIs(agent.tasks.search, memory)
            self.assertGreater(len(memory.cells), 0)
        finally: await agent.close()


class SearchEnhancementTests(unittest.TestCase):
    def test_known_source_revisit_exceeds_80_unit_limit_and_does_not_burn_blind_search_budget(self):
        clock = [0.0]
        observed = observation()
        # Build a 120-unit observed land corridor eastward (gx = 0..30, gz = 0)
        observed["perception"]["cells"] = [
            {"gx": gx, "gz": gz, "land": True}
            for gx in range(-2, 32) for gz in (-1, 0, 1)
        ]
        observed["perception"]["points"] = [
            {"id": "4:0", "x": 16, "z": 0},
            {"id": "-2:0", "x": -8, "z": 0},
        ]
        runtime = CompanionTasks(clock=lambda: clock[0])
        # Remember a cutgrass at x=120, z=0 (beyond LOCAL_ROUTE_LIMIT=80, within KNOWN_ROUTE_LIMIT=320)
        runtime.search.observe(observed)
        runtime.search.sources[501] = {
            "guid": 501, "prefab": "grass", "product": "cutgrass",
            "x": 120, "z": 0, "seen_at": 0.0, "available": True,
        }
        # Advance clock past old 300s TTL (to 500s, still within 900s KNOWN_SOURCE_TTL)
        clock[0] = 500.0
        # Give a tiny blind-search distance budget (8 units) so a 16-unit leg would fail if charged to blind budget
        runtime.adopt(board(task("grass", "cutgrass", search_budget_distance=8)), observed)
        selected, op, args = runtime.next_action(observed)
        self.assertEqual((selected["id"], op, args["point_id"]), ("grass", "search", "4:0"))
        self.assertEqual(runtime.search.strategy, "known_source")
        runtime.note_action(selected, op, args)
        # Revisit must not charge blind-search budget
        self.assertFalse(runtime.goals.navigation)
        clock[0] = 504.0
        relocate(observed, 16, 0)
        runtime.on_result("grass", {"status": "completed", "reason": "search_leg_arrived"}, observed)
        self.assertEqual(runtime.goals.records["grass"]["distance"], 0.0)
        self.assertEqual(runtime.goals.records["grass"]["seconds"], 0.0)

    def test_truncated_work_targets_cleans_stale_near_trees_but_preserves_far_memory(self):
        observed = observation()
        observed["work_targets_complete"] = False
        observed["work_targets"] = [
            {"guid": 200, "prefab": "evergreen", "work": "CHOP", "products": ["log"], "distance": 4, "x": 4, "z": 0},
            {"guid": 201, "prefab": "evergreen", "work": "CHOP", "products": ["log"], "distance": 12, "x": 12, "z": 0},
        ]
        memory = ResourceSearch()
        memory.observe(observed)
        # Simulate dense forest: 24 trees reported up to distance 10, guid=200 (at dist 4) is gone, guid=201 (at dist 12) is outside cutoff
        observed["version"] += 1
        observed["work_targets"] = [
            {"guid": 300 + i, "prefab": "evergreen", "work": "CHOP", "products": ["log"],
             "distance": 6.0 + (i % 5), "x": 6.0 + (i % 5), "z": 0}
            for i in range(24)
        ]
        memory.observe(observed)
        self.assertFalse(memory.sources[(200, "log")]["available"])
        self.assertTrue(memory.sources[(201, "log")]["available"])

    def test_inventory_default_heuristics_and_source_prefabs_filter(self):
        observed = observation()
        observed["capabilities"] += ["work", "equip"]
        observed["equipment"] = [{"guid": 50, "prefab": "axe", "usable": True, "equipped": True, "tools": ["CHOP"]}]
        observed["places"] = {"home": {"id": "home:1", "x": 0, "z": 0}}
        observed["work_targets"] = [
            # Inside home protection radius (<=10)
            {"guid": 10, "prefab": "evergreen", "work": "CHOP", "products": ["log"], "remaining": 15, "stage": 3, "distance": 3, "x": 3, "z": 0},
            # Outside home protection radius (>10): small vs tall
            {"guid": 11, "prefab": "deciduoustree", "work": "CHOP", "products": ["log"], "remaining": 5, "stage": 1, "distance": 11, "x": 11, "z": 0},
            {"guid": 12, "prefab": "deciduoustree", "work": "CHOP", "products": ["log"], "remaining": 15, "stage": 3, "distance": 13, "x": 13, "z": 0},
        ]
        # 1) Default heuristic (no extra LLM params): skips home tree (10) and prefers tall tree (12) over small tree (11)
        runtime = CompanionTasks()
        runtime.adopt(board(task("wood", "log")), observed)
        selected, op, args = runtime.next_action(observed)
        self.assertEqual((selected["id"], op, args), ("wood", "work", {"target_guid": 12, "work": "CHOP"}))

        # 2) source_prefabs=['evergreen'] filters out deciduoustree; if no evergreen exists, search omits excluded product
        observed_only_birch = observation()
        observed_only_birch["capabilities"] += ["work", "equip"]
        observed_only_birch["equipment"] = [{"guid": 50, "prefab": "axe", "usable": True, "equipped": True, "tools": ["CHOP"]}]
        observed_only_birch["work_targets"] = [
            {"guid": 12, "prefab": "deciduoustree", "work": "CHOP", "products": ["log"], "remaining": 15, "stage": 3, "distance": 6, "x": 6, "z": 0},
        ]
        t_ev = {"id": "ev_only", "title": "Only evergreen", "target": {"type": "inventory", "prefab": "log", "count": 4, "source_prefabs": ["evergreen"]}}
        runtime2 = CompanionTasks()
        runtime2.adopt(board(t_ev), observed_only_birch)
        _, op2, args2 = runtime2.next_action(observed_only_birch)
        self.assertEqual((op2, args2["products"]), ("search", []))

        # 3) Dropped pickup log on the ground is still collected even when source_prefabs=['deciduoustree']
        observed["nearby"] = [{"guid": 99, "prefab": "log", "product": "log", "kind": "pickup", "distance": 2, "x": 2, "z": 0}]
        t_birch = {"id": "birch", "title": "Chop birch", "target": {"type": "inventory", "prefab": "log", "count": 4, "source_prefabs": ["deciduoustree"]}}
        runtime3 = CompanionTasks()
        runtime3.adopt(board(t_birch), observed)
        self.assertEqual(runtime3.next_action(observed)[1:], ("collect", {"target_guid": 99}))

    def test_standalone_explore_task_direction_prior_progress_and_stop_on_products(self):
        observed = observation()
        observed["perception"]["cells"] = [
            {"gx": gx, "gz": gz, "land": True, "room_type": "BGGrass" if gx < 0 else "BGDirt"}
            for gx in range(-4, 5) for gz in range(-2, 3)
        ]
        observed["perception"]["points"] = [
            {"id": "4:0", "x": 16, "z": 0},
            {"id": "-4:0", "x": -16, "z": 0},
        ]
        # 1) Direction bias: east picks 4:0
        runtime = CompanionTasks()
        runtime.adopt(board({"id": "scout_e", "title": "Scout east", "target": {"type": "explore", "cells": 8, "direction": "east"}}), observed)
        selected, op, args = runtime.next_action(observed)
        self.assertEqual((selected["id"], op, args["point_id"], args["products"]), ("scout_e", "search", "4:0", []))
        self.assertEqual(runtime.search.strategy, "explore_direction")

        # Verify CompanionBridge accepts empty products list for pure explore
        bridge = CompanionBridge(TOKEN, clock=lambda: 0)
        data = state()
        data["companion"] = observed
        bridge.exchange({"token": TOKEN, "session_id": "local", "sequence": 1, "state": data})
        self.assertEqual(bridge.action("search", bridge.observe()["observation_id"], args)["status"], "queued")

        # 2) stop_on_products automatically routes via room_resources prior without needing room_types
        runtime2 = CompanionTasks()
        runtime2.adopt(board({"id": "scout_grass", "title": "Find grass", "target": {"type": "explore", "cells": 8, "stop_on_products": ["cutgrass"]}}), observed)
        _, op2, args2 = runtime2.next_action(observed)
        self.assertEqual((op2, args2["point_id"], args2["products"]), ("search", "-4:0", ["cutgrass"]))
        self.assertEqual(runtime2.search.strategy, "explore_prior")

        # 3) Cell progress completion
        relocate(observed, 16, 0)
        self.assertEqual(runtime.view(observed)["status"], "completed")

        # 4) stop_on_products completes immediately when goldnugget rock appears
        observed2 = observation()
        runtime3 = CompanionTasks()
        runtime3.adopt(board({"id": "find_gold", "title": "Find gold", "target": {"type": "explore", "cells": 40, "stop_on_products": ["goldnugget"]}}), observed2)
        _, op3, args3 = runtime3.next_action(observed2)
        self.assertEqual((op3, args3["products"]), ("search", ["goldnugget"]))
        observed2["version"] += 1
        observed2["work_targets"] = [{"guid": 88, "prefab": "rock2", "work": "MINE", "products": ["rocks", "flint", "goldnugget"], "distance": 5, "x": 5, "z": 0}]
        view3 = runtime3.view(observed2)
        self.assertEqual(view3["status"], "completed")
        self.assertEqual(view3["tasks"][0].get("found_product"), "goldnugget")
