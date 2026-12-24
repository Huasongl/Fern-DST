"""Offline two-actor tests using only observations a player could have made."""
import math
import unittest

from executor.companion_search import ResourceSearch
from executor.companion_tasks import CompanionTasks
from executor.team_runner import idle_leg
from executor.world_graph import WorldGraph
from test_companion_search import board, task, observation, relocate


def actor(slot="buddy2", x=0, z=0):
    o=observation()
    o.update(buddy_id=slot,world=dict(world_id="island",phase="day",day=2,
                                      season="autumn",seconds_until_next_phase=240))
    o["buddy"].update(hunger=55,hunger_max=150,prefab="wilson",inventory={"torch":1})
    relocate(o,x,z)
    return o


def inlet(open_end=True):
    o=actor()
    for c in o["perception"]["cells"]:
        if c["gx"]==1 and (not open_end or c["gz"]<2):
            c["land"]=False
    # Include a tempting but invalid straight segment across the inlet.
    return o


def move(x,z):
    return board(dict(id="walk",title="walk",target=dict(type="move_to",x=x,z=z)))


def carrot(x):
    return dict(guid=17,product="carrot",prefab="carrot_planted",x=x,z=0,
                distance=abs(x),can_take=True,kind="pick")


class SharedRoutes(unittest.TestCase):
    def test_placed_fire_not_repeated_when_scan_misses_it(self):
        o=actor("buddy1")
        o.update(structures=[],recipes=dict(campfire=dict(product="campfire",supported=True,ready=True,placement=True)))
        o["capabilities"].append("place")
        rt=CompanionTasks()
        task=dict(id="fire",title="fire",target=dict(type="structure",prefab="campfire",
                  recipe_id="campfire",x=0,z=0,radius=3))
        rt.adopt(board(task),o)
        selected,op,args=rt.next_action(o)
        self.assertEqual(op,"place")
        rt.note_action(selected,op,args)
        rt.on_result("fire",dict(status="completed",reason="new_structure_observed"),o)
        self.assertEqual(rt.view(o)["tasks"][0]["status"],"done")

    def test_disconnected_source_does_not_steal_a_reachable_alternative(self):
        s=ResourceSearch()
        o=inlet(False)
        o["nearby"]=[carrot(12),dict(carrot(-16),guid=19)]
        op,args=idle_leg(o,"buddy2",[],search=s)
        self.assertEqual((op,s.strategy,args["point_id"]),("search","known_source","-4:0"))
        self.assertNotIn("carrot",args["products"])

    def test_crossing_is_rechecked_after_each_leg(self):
        o=inlet()
        s=ResourceSearch()
        s.observe(o)
        pos=(0,0)
        seen=set()
        for _ in range(8):
            if not s.shore_check(12,0):break
            leg=s.select_waypoint(12,0,o,connected_only=True)
            self.assertTrue(leg)
            self.assertNotIn(leg["id"],seen)
            self.assertIsNone(s.shore_check(leg["x"],leg["z"]))
            seen.add(leg["id"])
            s.start_leg("walk",dict(point_id=leg["id"],x=leg["x"],z=leg["z"],products=[]))
            pos=leg["x"],leg["z"]
            relocate(o,*pos)
            for c in o["perception"]["cells"]:
                if c["gx"]==1 and c["gz"]<2:c["land"]=False
            s.observe(o)
            s.result("completed","search_leg_arrived")
        self.assertTrue(seen)
        self.assertLessEqual(math.dist(pos,(12,0)),20)
        self.assertIsNone(s.shore_check(12,0))

    def test_short_move_detours_on_observed_land(self):
        o=inlet()
        a=CompanionTasks()
        a.adopt(move(12,0),o)
        _,op,args=a.next_action(o)
        self.assertEqual((op,args.get("point_id")),("search","0:2"))
        self.assertEqual(args["products"],[])

    def test_unreachable_bank_and_water_target_do_not_issue_move(self):
        for x in (4,12):
            o=inlet(False)
            a=CompanionTasks()
            a.adopt(move(x,0),o)
            _,op,args=a.next_action(o)
            self.assertEqual(op,"needs_replan")
            self.assertIn(args["reason"],("move_to_blocked_destination","distant_move_to_unreachable"))

    def test_off_bank_pickup_walks_first_without_false_resource_stop(self):
        o=inlet()
        o["nearby"]=[carrot(12)]
        a=CompanionTasks()
        a.adopt(board(task("food","carrot")),o)
        _,op,args=a.next_action(o)
        self.assertEqual((op,args.get("point_id"),args.get("products")),("search","0:2",[]))
        relocate(o,8,0)
        o["nearby"][0]["distance"]=4
        self.assertEqual(a.next_action(o)[1],"collect")

    def test_idle_food_reuses_another_actors_sighting_and_reserves_it(self):
        graph=WorldGraph()
        observer=actor("buddy1",32)
        observer["nearby"]=[dict(carrot(32),distance=0)]
        ResourceSearch(graph=graph).observe(observer)
        o=actor()
        s=ResourceSearch(graph=graph)
        op,args=idle_leg(o,"buddy2",[],search=s)
        self.assertEqual((op,s.strategy,args["point_id"]),("search","known_source","4:0"))
        self.assertIn("carrot",args["products"])
        s.start_leg("idle_supply",args,target={"type":"idle_supply"})
        self.assertEqual([l.guid for l in graph.area_reservations.active()],[17])
        other=ResourceSearch(graph=graph)
        idle_leg(actor("buddy3"),"buddy3",[],search=other)
        self.assertNotEqual(other.strategy,"known_source")

    def test_exhausted_or_other_world_food_is_not_a_destination(self):
        graph=WorldGraph()
        o=actor("buddy1",32)
        o["nearby"]=[dict(carrot(32),distance=0)]
        a=ResourceSearch(graph=graph)
        a.observe(o)
        o["nearby"]=[]
        a.observe(o)
        b=ResourceSearch(graph=graph)
        idle_leg(actor(),"buddy2",[],search=b)
        self.assertNotEqual(b.strategy,"known_source")
        o["nearby"]=[dict(carrot(32),distance=0)]
        a.observe(o)
        other=actor()
        other["world"]["world_id"]="different"
        idle_leg(other,"buddy2",[],search=b)
        self.assertNotEqual(b.strategy,"known_source")
        self.assertNotIn(17,graph.sources)

    def test_stalled_search_does_not_reverse_a_completed_leg(self):
        s=ResourceSearch()
        o=actor()
        _,args=idle_leg(o,"buddy2",[],search=s)
        self.assertTrue(args["products"])
        s.start_leg("idle_supply",args,target={"type":"idle_supply"})
        relocate(o,args["x"],args["z"])
        s.observe(o)
        s.result("completed","search_leg_arrived")
        nxt=idle_leg(o,"buddy2",[],search=s)
        self.assertTrue(nxt)
        self.assertNotEqual(nxt[1]["point_id"],"0:0")

    def test_known_ore_beats_empty_frontier_for_equipped_scout(self):
        g=WorldGraph()
        a=ResourceSearch(graph=g)
        for x in range(16,177,16):
            o=actor("buddy1",x)
            if x==176:
                o["work_targets"]=[dict(guid=101,work="MINE",products=["goldnugget"],
                                         prefab="rock2",x=x,z=0,remaining=4)]
            a.observe(o)
        miner=ResourceSearch(graph=g)
        obs=actor("buddy3")
        obs["equipment"]=[dict(usable=True,tools=["MINE"],prefab="pickaxe")]
        p=miner.select_explore(obs,stop_on_products=["goldnugget"],survey="opening")
        self.assertEqual((miner.strategy,p["id"]),("known_source","4:0"))
        obs["equipment"]=[]
        miner.select_explore(obs,stop_on_products=["goldnugget"],survey="opening")
        self.assertNotEqual(miner.strategy,"known_source")
