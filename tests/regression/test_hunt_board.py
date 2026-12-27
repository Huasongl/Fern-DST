import tempfile
import unittest
from pathlib import Path

from team_capabilities.execution.buddy_forage import Forager
from team_capabilities.combat.buddy_hunts import route, share, sister_window
from team_capabilities.runtime.buddy_roles import Router
from .test_squad4_handoff_and_evening import make_squad4

class HuntTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.router=Router(Path(tmp.name))
        self.rows=make_squad4()
        self.obs={k:r["observation"] for k,r in self.rows.items()}
        for o in self.obs.values():
            o["buddy"]["inventory"]={"torch":1}
            o["equipment"]=[dict(guid=17,prefab="torch",usable=True,fuel_percent=1)]
            o["world"]["day"]=1
            o["capabilities"]+=["search","move","home","combat","equip","give_buddy"]
            o["perception"]["points"]=[{"x":4,"z":8}]
        self.w=self.obs["buddy1"]
        self.g=self.obs["buddy4"]
        self.w["sister_ready"]=True
        self.g["equipment"]+=[dict(guid=19,prefab="wathgrithrhat",usable=True),dict(guid=20,prefab="spear_wathgrithr",usable=True)]
        self.update()

    def update(self,t=10):
        self.router.update(self.rows,t)

    def task(self,slot):
        return Forager(slot).patch(self.rows[slot],200)["tasks"][0]["target"]

    def test_report_routes_but_does_not_attack_blindly(self):
        self.obs["buddy3"]["enemies"]=[dict(prefab="tallbird",x=41,z=0,guid=21,distance=10,hostile=True,health=800)]
        self.update()
        t=self.task("buddy4")
        self.assertEqual(t["type"],"move_to")
        self.assertLess(t["x"],41)
        self.obs["buddy3"]["enemies"]=[]
        self.update(27)
        self.assertEqual(self.task("buddy4")["type"],"move_to")
        self.update(50)
        self.assertNotEqual(self.task("buddy4")["type"],"move_to")

    def test_local_target_requires_kit_and_one_bird(self):
        self.g["enemies"]=[dict(prefab="tallbird",guid=23,x=12,z=2,health=800,distance=12)]
        self.update()
        t=self.task("buddy4")
        self.assertEqual((t["type"],t["target_guid"]),("attack",23))
        self.assertFalse(route(self.rows["buddy4"],"buddy4",["attack"]))
        self.g["enemies"].append(dict(prefab="tallbird",guid=24,health=800))
        self.assertFalse(route(self.rows["buddy4"],"buddy4",()))
        self.g["enemies"].pop()
        self.g["equipment"].pop()
        self.assertFalse(route(self.rows["buddy4"],"buddy4",()))

    def test_sister_window_relaxes_hunger_only_for_healthy_wendy_and_short_guard(self):
        row = self.rows["buddy1"]
        b = self.w["buddy"]
        self.w.update(sister_summoned=True, sister_target="frog")
        for health, hunger in ((150, 52.5), (80, 67.5), (150, 75)):
            b.update(health=health, hunger=hunger, hunger_max=150)
            self.assertIsNone(sister_window(dict(row, _guard_short=False)))
            self.assertEqual(sister_window(dict(row, _guard_short=True)), ("hunt", 5))
        row["_guard_short"] = True
        b.update(health=79, hunger=75)
        self.assertIsNone(sister_window(row))
        b.update(health=150, hunger=45)
        self.assertIsNone(sister_window(row))
        b.update(hunger=46)
        self.w.update(sister_summoned=False)
        b["inventory"]["abigail_flower"] = 1
        self.assertEqual(sister_window(row), ("summon", 3))

    def test_scouting_with_torch_and_sister_only(self):
        self.assertEqual(self.task("buddy1")["stop_on_pois"],["pond","spiderden"])
        self.g["equipment"]=self.g["equipment"][:1]
        self.assertEqual(self.task("buddy4")["type"],"explore")
        self.w["sister_ready"]=False
        self.assertFalse(route(self.rows["buddy1"],"buddy1",()))
        self.w["sister_ready"]=True
        self.w["world"]["phase"]="night"
        self.assertFalse(route(self.rows["buddy1"],"buddy1",()))

    def test_reserve_only_returns_on_new_catch(self):
        actor=Forager("buddy4")
        bag=self.g["buddy"]["inventory"]
        bag["meat"]=1
        self.update()
        actor.patch(self.rows["buddy4"],200)
        self.g["buddy"]["position"]=dict(x=-35,z=6)
        self.update()
        self.assertEqual(actor.patch(self.rows["buddy4"],210)["tasks"][0]["target"]["type"],"explore")
        bag["meat"]=2
        self.update()
        self.assertEqual(actor.patch(self.rows["buddy4"],220)["tasks"][0]["target"]["type"],"return_home")

    def test_moderately_hungry_wendy_closes_to_sister_range(self):
        b=self.w["buddy"]
        pos=b["position"]
        b["hunger"]=.4*b["hunger_max"]
        self.w["enemies"]=[dict(prefab="frog",x=pos["x"]+15,z=pos["z"],health=100,distance=15)]
        self.update()
        step=self.task("buddy1")
        self.assertEqual(step["x"],pos["x"]+8)
        self.assertEqual(step["arrival_radius"],2.5)
        self.assertLessEqual(self.w["enemies"][0]["x"]-step["x"]+step["arrival_radius"],10)
        b["hunger"]=.2*b["hunger_max"]
        self.assertFalse(route(self.rows["buddy1"],"buddy1",()))
        b["hunger"]=.4*b["hunger_max"]
        self.w["sister_ready"]=False
        self.assertFalse(route(self.rows["buddy1"],"buddy1",()))

    def test_pond_regen_is_a_revisit_hint_not_a_spawn(self):
        from team_capabilities.combat.buddy_hunts import HuntBoard
        board=HuntBoard()
        o=self.w
        o["world"].update(day=2,time=.1)
        p=dict(prefab="pond",x=70,z=20,spawning=True,frogs_in=0,frogs_out=0,regen_seconds=60)
        o["perception"]["pois"]=[p]
        def mark():
            return next(m for m in board.update(o["world"]["world_id"],self.rows,10) if m["kind"]=="pond")
        self.assertGreater(mark()["frog_recheck_days"],0)
        p.update(frogs_in=1,spawn_seconds=15)
        self.assertLess(mark()["frog_recheck_days"],.1)
        p["frogs_out"]=1
        self.assertNotIn("frog_recheck_days",mark())
        o["perception"]["pois"].append(dict(p,x=66,frogs_out=0,spawn_seconds=22))
        marks={m["x"]:m for m in board.update(o["world"]["world_id"],self.rows,11) if m["kind"]=="pond"}
        self.assertGreater(marks[66]["frog_recheck_days"],0)
        self.assertNotIn("frog_recheck_days",marks[70])
        self.assertTrue(marks[70]["recent_frogs"])
        self.assertNotIn("recent_frogs",marks[66])
        o["perception"]["pois"]=[]
        self.assertFalse(any(m.get("recent_frogs") for m in board.update(o["world"]["world_id"],self.rows,50)))

    def test_sister_approaches_just_out_of_range(self):
        pos=self.w["buddy"]["position"]
        self.w["enemies"]=[dict(prefab="frog",x=pos["x"]+15,z=pos["z"],health=100,distance=15)]
        self.update()
        goal=self.task("buddy1")
        self.assertEqual((goal["type"],goal["x"]),("move_to",pos["x"]+8))
        self.w["enemies"].append(dict(prefab="hound",hostile=True,distance=15))
        self.assertFalse(route(self.rows["buddy1"],"buddy1",()))

    def test_report_separates_returns_from_transfer_receipts(self):
        import json
        from team_capabilities.observability import hunt_report
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            log=p/"Fern-DST/logs"
            log.mkdir(parents=True)
            rows=[dict(kind="hunt",hunter="buddy4",prefab="tallbird")]
            rows.extend(dict(kind="sample",party=dict(buddy4=dict(base=dict(distance=d),inv=dict(meat=2))))
                        for d in (18,8,4,7))
            (p/"events.jsonl").write_text("\n".join(map(json.dumps,rows)),encoding="utf8")
            actions=[dict(buddy_id="buddy4",action_id="a",event="action_queued",op="give_buddy",
                          args=dict(prefab="meat",target_buddy_id="buddy2",total_count=2)),
                     dict(buddy_id="buddy4",action_id="a",event="action_result",status="completed",reason="one_item_transferred")]
            (log/"companion_agent.jsonl").write_text("\n".join(map(json.dumps,actions+actions[1:])),encoding="utf8")
            self.assertEqual([sum(c.values()) for c in hunt_report.summary(p)],[1,2,1])

    def test_trip_count_excludes_carried_reserves_and_death(self):
        import json
        from team_capabilities.observability import hunt_report
        from collections import Counter
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            rows=[dict(kind="sample",party=dict(buddy4=dict(base=dict(distance=d),inv=dict(meat=n),dead=dead)))
                  for d,n,dead in [(4,1,False),(18,1,False),(5,1,False),(18,3,False),(6,3,False),
                                   (19,4,False),(17,0,True),(5,4,False)]]
            (p/"events.jsonl").write_text("\n".join(map(json.dumps,rows)),encoding="utf8")
            trips=Counter()
            hunt_report.summary(p,trips=trips)
            self.assertEqual(trips,{("buddy4",):1})
            hunt_report.write(p)
            self.assertIn("buddy4 × 1",(p/"hunt_report.md").read_text(encoding="utf8"))

    def test_nearby_hazard_blocks_route_and_new_world_forgets(self):
        self.obs["buddy3"]["perception"]["pois"]=[dict(prefab="pond",x=35,z=0)]
        self.update()
        self.assertEqual(self.task("buddy1")["type"],"move_to")
        self.obs["buddy3"]["enemies"]=[dict(prefab="hound",guid=22,x=33,z=1,hostile=True)]
        self.update()
        self.assertNotEqual(self.task("buddy1")["type"],"move_to")
        for o in self.obs.values():
            o["world"]["world_id"]="new"
            o["perception"]["pois"]=[]
            o["enemies"]=[]
        self.update()
        self.assertFalse(self.rows["buddy1"]["household"]["hunt_marks"])

    def test_rotate_visited_pond_and_keep_fresh_frog_sightings(self):
        pos=self.w["buddy"]["position"]
        pond=dict(prefab="pond",x=pos["x"]+6,z=pos["z"])
        self.w["perception"]["pois"]=[pond]
        self.update(20)
        self.w["perception"]["pois"]=[]
        self.w["buddy"]["position"]={"x":pos["x"]-27,"z":pos["z"]}
        self.w["sister_active"]=True
        self.update(24)
        self.assertFalse(route(self.rows["buddy1"],"buddy1",()))
        self.w["sister_active"]=False
        self.assertEqual(self.task("buddy1")["type"],"explore")
        self.obs["buddy3"]["enemies"]=[dict(pond,prefab="frog",health=100)]
        self.update(25)
        self.assertEqual(self.task("buddy1")["type"],"move_to")
        self.obs["buddy3"]["enemies"]=[]
        self.update(72)
        self.assertEqual(self.task("buddy1")["type"],"move_to")

    def test_meat_returns_and_goes_to_cook(self):
        self.g["buddy"]["inventory"]["meat"]=2
        self.g["buddy"]["position"]=dict(x=-35,z=6)
        self.update()
        self.assertEqual(self.task("buddy4")["type"],"return_home")
        self.g["buddy"]["position"]=dict(x=-2,z=2)
        self.update()
        t=self.task("buddy4")
        self.assertEqual((t["type"],t["target_buddy_id"],t["count"]),("give_buddy","buddy2",1))

    def test_hungry_guard_gets_priority_no_raw_monster_meat(self):
        self.g["buddy"]["hunger"]=42
        self.w["buddy"]["inventory"].update(froglegs=3,monstermeat=3)
        self.update()
        self.assertEqual(self.task("buddy1")["target_buddy_id"],"buddy4")
        self.w["buddy"]["inventory"].pop("froglegs")
        self.update()
        self.assertFalse(share(self.rows))
