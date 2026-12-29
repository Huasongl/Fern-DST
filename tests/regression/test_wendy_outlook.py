"""Regression scenarios for solo Wendy's autumn planning and execution."""
import json
import tempfile
import unittest
from pathlib import Path

from executor.board_contract import validate_plan
from executor.companion_search import ResourceSearch
from executor.companion_tasks import CompanionTasks, _work_matches, validate_target
from executor.team_runner import nearby_loot, _next_loot
from executor.world_graph import WorldGraph
from team_capabilities.observability.decision_history import Observer, utc
from team_capabilities.planning.solo_build import camp_facts, solo_guide
from team_capabilities.runtime.buddy_roles import brief
from . import test_solo_quarry


def recipe(**needs):
    return dict(supported=True, ingredients=[dict(prefab=p, count=n) for p,n in needs.items()])


class WendyOutlook(unittest.TestCase):
    def test_helmet_separate_from_weapon_and_touch_stone_memory(self):
        from team_capabilities.planning.wendy_outlook import combat_helmet
        recipes = dict(footballhat=recipe(pigskin=1, rope=1), rope=recipe(cutgrass=3))
        stock = dict(pigskin=1, cutgrass=2)
        self.assertEqual(combat_helmet(recipes, stock, [])["还缺"], {"cutgrass": 1})
        hat = dict(prefab="footballhat", usable=True)
        self.assertEqual(combat_helmet(recipes, stock, [hat])["状态"], "可换上")
        hat.update(equipped=True)
        self.assertEqual(combat_helmet(recipes, stock, [hat])["状态"], "已装备")
        hat.update(usable=False)
        self.assertEqual(combat_helmet(recipes, stock, [hat])["状态"], "不可用")
        with tempfile.TemporaryDirectory() as folder:
            graph = WorldGraph(persist_root=folder)
            pois = [dict(prefab=p, guid=k, x=k, z=4) for k,p in
                    enumerate(("pighead", "resurrectionstone", "pighouse"), start=1)]
            graph.observe(dict(world=dict(world_id="duo", day=7),
                               perception=dict(cell_size=4, cells=[], pois=pois)))
            self.assertEqual({p["prefab"] for p in graph.summary(None)["field_notes"]},
                             {p["prefab"] for p in pois})

    def test_cap_revisit_is_not_a_live_pick(self):
        with tempfile.TemporaryDirectory() as folder:
            graph = WorldGraph(persist_root=folder)
            obs = dict(world=dict(world_id="w", day=2), buddy=dict(prefab="wendy", inventory={}),
                       perception=dict(cell_size=4, cells=[], pois=[
                           dict(prefab="blue_mushroom", x=4, z=3, depleted=True),
                           dict(prefab="green_mushroom", x=3, z=1, harvestable=True),
                           dict(prefab="tallbirdnest", x=7, z=3)]))
            graph.observe(obs)
            board = dict(world_map=graph.summary(None))
            self.assertIn("tallbirdnest", {p["prefab"] for p in board["world_map"]["field_notes"]})
            for who in ("wendy", "wickerbottom"):
                obs["buddy"]["prefab"] = who
                facts = camp_facts(dict(observation=obs, current_task_board=board))
                blue, green = facts["菇点回访（上次目击，采前复查）"]
                self.assertTrue(blue["depleted"])
                self.assertEqual((blue["open_phase"],green["open_phase"]), ("night", "dusk"))
                self.assertNotIn("harvestable", green)

    def test_close_drop_after_hound_with_neutral_bystanders(self):
        from team_capabilities.survival.buddy_escape_guard import blocked_products
        drop = dict(product="monstermeat", prefab="monstermeat", kind="pickup",
                    can_take=True, x=186.24, z=327.48, guid=122290)
        pig = dict(prefab="pigman", hostile=False, targeting_owner=False, targeting_buddy=False)
        obs = dict(buddy=dict(position=dict(x=185.48, z=328.98)), nearby=[drop], enemies=[pig])
        zone = dict(source="live_threat", persistent=True, area=[6, 10],
                    enemy_prefabs=["hound"], expires_in_s=232)
        self.assertFalse(blocked_products(obs, [zone]))
        for enemies in (None, [dict(pig, targeting_buddy=True)], [dict(pig, hostile=True)],
                        [dict(pig, prefab="spiderden")], [dict(pig, prefab="hound")], [{}]):
            self.assertTrue(blocked_products(dict(obs, enemies=enemies), [zone]))
        for changed in (dict(escape=True), dict(guarding=True), dict(_team_claimed_guids=[122290]),
                        dict(nearby=[dict(drop, x=190)]), dict(nearby=[dict(drop, kind="pick")]),
                        dict(nearby=[dict(drop, owner_guid=10)])):
            self.assertTrue(blocked_products(dict(obs, **changed), [zone]))
        self.assertTrue(blocked_products(obs, [zone, dict(zone, enemy_prefabs=["bishop"])]))
        self.assertTrue(blocked_products(obs, [dict(zone, source="thrash")]))

    def test_nearby_food_after_frogs_with_neutral_bystanders(self):
        from team_capabilities.survival.buddy_escape_guard import blocked_products
        berry = dict(product="berries", prefab="berrybush", kind="pick", guid=102914,
                     can_take=True, x=125.25, z=389.81)
        carrot = dict(berry, product="carrot", prefab="carrot_planted", x=130.43, guid=108552)
        crow = dict(prefab="crow", hostile=False, targeting_owner=False, targeting_buddy=False)
        cat = dict(crow, prefab="catcoon")
        obs = dict(buddy=dict(position=dict(x=124.74, z=382.57)),
                   nearby=[berry], enemies=[crow, cat])
        zone = dict(source="live_threat", persistent=False, area=[4, 12],
                    enemy_prefabs=["frog"], expires_in_s=58)
        self.assertFalse(blocked_products(obs, [zone]))
        self.assertFalse(blocked_products(dict(obs, buddy=dict(position=dict(x=128.4,z=390.42)),
                                               nearby=[berry,carrot]), [zone]))
        for changes in (dict(guarding=True), dict(escape=True), dict(enemies=[dict(cat,hostile=True)]),
                        dict(enemies=[dict(cat,targeting_owner=True)]),dict(enemies=[dict(crow,prefab="frog")]),
                        dict(_team_claimed_guids=[berry["guid"]]), dict(enemies=None)):
            self.assertEqual(blocked_products(dict(obs, **changes), [zone]), {"berries"})
        for change in (dict(can_take=False),dict(reserved=True),dict(z=398),dict(prefab="unknown"),
                       dict(owner_guid=3),dict(kind="work")):
            self.assertTrue(blocked_products(dict(obs,nearby=[dict(berry, **change)]), [zone]))
        for changes in (dict(source="thrash"),dict(persistent=True),dict(enemy_prefabs=["frog","bishop"])):
            self.assertTrue(blocked_products(obs, [dict(zone, **changes)]))

    def test_visible_frog_loot_after_encounter(self):
        from team_capabilities.survival.buddy_escape_guard import blocked_products
        drop = dict(product="froglegs", kind="pickup", can_take=True, x=3, z=3)
        obs = dict(buddy=dict(position=dict(x=6,z=6)), nearby=[drop], enemies=[])
        zone = dict(source="live_threat", persistent=False, area=[0,0],
                    enemy_prefabs=["frog"], expires_in_s=60)
        self.assertFalse(blocked_products(obs, [zone]))
        self.assertTrue(blocked_products(dict(obs, enemies=[dict(prefab="frog")]), [zone]))
        self.assertTrue(blocked_products(dict(obs, enemies=None), [zone]))
        self.assertTrue(blocked_products(obs, [zone, dict(zone, enemy_prefabs=["hound"])]))
        self.assertTrue(blocked_products(obs, [dict(zone, persistent=True)]))
        self.assertTrue(blocked_products(dict(obs, nearby=[dict(drop, x=-5)]), [zone]))

    def test_winter_baskets_and_unseen_chest(self):
        obs = dict(buddy=dict(prefab="wendy", inventory=dict(silk=4, houndstooth=1, pigskin=1)),
                   farm=dict(solo_storage=True, supplies_bins=[1,2,3]),
                   containers=[dict(guid=1,contents_known=True,items=[dict(prefab="silk",count=5)]),
                               dict(guid=2,contents_known=False,items=[dict(prefab="log",count=12)])],
                   recipes=dict(tent=recipe(silk=6,rope=3,twigs=4),
                                sewing_kit=recipe(silk=8,houndstooth=2,log=1),
                                footballhat=recipe(pigskin=1,rope=1),hambat=recipe(pigskin=1,twigs=2,meat=2)),
                   thermal=dict(stones=[dict(durability=.13)]),
                   perception=dict(pois=[dict(prefab="spiderden",stage=3,guards_inside=5)]),
                   sister_summoned=True, sister_health=400,sister_distance=3)
        row = dict(observation=obs)
        facts = camp_facts(row)["出门核对"]
        self.assertEqual(brief(row)["sister_health"], 400)
        self.assertEqual(facts["附近蛛巢"][0]["guards_inside"], 5)
        self.assertEqual(facts["保暖"]["stones"][0]["durability"], .13)
        self.assertEqual(facts["容器另计"]["登记但未见"],[3])
        self.assertEqual(facts["容器另计"]["附近容器"][0]["已见物资"],{"silk":5})
        self.assertNotIn("已见物资",facts["容器另计"]["附近容器"][1])
        self.assertEqual(facts["各方案按随身单独试算"]["帐篷和针线包"]["还缺"]["silk"],10)
        self.assertEqual(facts["各方案按随身单独试算"]["猪皮帽和火腿棒"]["还缺"]["pigskin"],1)
        self.assertEqual(obs["buddy"]["inventory"]["silk"],4)

    def test_landmarks_and_mobile_clues_are_distinct(self):
        with tempfile.TemporaryDirectory() as folder:
            g = WorldGraph(persist_root=folder)
            obs = dict(world=dict(world_id="test1",day=17),
                       perception=dict(cell_size=4,cells=[dict(gx=0,gz=0,land=True,road=True,road_kind="trail")],
                                       pois=[dict(prefab="pighouse",guid=4,x=2,z=2)]),
                       enemies=[dict(prefab="knight",guid=5,x=20,z=10)])
            g.observe(obs)
            g.save(force=True)
            other = WorldGraph(persist_root=folder)
            other.reset("test1")
            self.assertEqual(other.cells[(0,0)]["road_kind"],"trail")
            self.assertEqual({p["prefab"] for p in other.summary(None)["field_notes"]},{"pighouse","knight"})
            self.assertNotIn("knight",[p["prefab"] for p in other.pois.values()])
            obs["perception"]["pois"][0]["guid"]=8
            obs.update(enemies=[])
            obs["world"]["day"]=21
            other.observe(obs)
            self.assertEqual(len(other.pois),1)
            self.assertEqual(other.sightings,{})
            other.reset("test2")
            self.assertNotIn("field_notes",other.summary(None))

    def test_road_preference_uses_safe_offers(self):
        search=ResourceSearch()
        search.position=(0,0)
        for x,z in [(0,0),(1,0),(0,1),(1,1)]:
            search.cells[x,z]=dict(land=True,road=(z==1))
        points=[dict(id="field",x=4,z=0),dict(id="road",x=0,z=4)]
        self.assertEqual(search._step_toward_point(points,4,4,20,exact=True)["id"],"road")
        self.assertEqual(search._step_toward_point(points[:1],4,4,20,exact=True)["id"],"field")

    def test_salvage_requires_one_explicit_observed_house(self):
        row=dict(prefab="pighouse",guid=88,work="HAMMER",products=["pigskin"],x=78,z=0,distance=3)
        plain=dict(type="inventory",prefab="pigskin",count=1,allow_search=False)
        self.assertFalse(_work_matches(row,plain))
        self.assertFalse(_work_matches(row,dict(plain,hammer_guid=87)))
        with self.assertRaises(ValueError):
            validate_target(dict(plain,hammer_guid=88,allow_search=True))
        selected=validate_target(dict(plain,hammer_guid=88))
        self.assertTrue(_work_matches(dict(row,prefab="pighead"),selected))
        self.assertFalse(_work_matches(dict(row,prefab="pighead"),plain))
        self.assertFalse(_work_matches(dict(row,prefab="mermhead"),selected))
        f=test_solo_quarry.SoloQuarry()
        f.setUp()
        f.o.update(work_targets=[row],nearby=[],equipment=[dict(guid=6,tools=["HAMMER"],
                     slot="hands",usable=True,equipped=True,prefab="hammer")])
        plan=dict(goal="取猪皮",tasks=[dict(id="pig",priority=1,title="野外猪房",target=selected)])
        c=CompanionTasks()
        c.adopt(validate_plan(plan,f.row),f.o)
        self.assertEqual(c.next_action(f.o)[1:],("work",dict(work="HAMMER",target_guid=88,salvage_house=True)))
        f.o["work_targets"]=[]
        self.assertNotEqual(c.next_action(f.o)[1],"work")

    def test_pick_in_hand_is_not_a_missing_pick(self):
        o=dict(recipes=dict(heatrock=dict(supported=True,product="heatrock",reason="ingredients_missing",
                 ingredients=[dict(prefab="pickaxe",missing=1)])),capabilities=["unequip","craft"],
               equipment=[dict(prefab="pickaxe",equipped=True,guid=17,can_unequip=True)])
        t=dict(type="inventory",recipe_id="heatrock",prefab="heatrock")
        self.assertEqual(CompanionTasks.recipe_action(t,o),("unequip",dict(item_guid=17)))
        o["equipment"][0]["can_unequip"]=False
        self.assertNotEqual(CompanionTasks.recipe_action(t,o)[0],"unequip")

    def test_vanished_drop_rechecks_only_reachable_unclaimed_stacks(self):
        for item in ("ice", "silk", "pigskin", "houndstooth", "gears"):
            with self.subTest(item=item):
                f=test_solo_quarry.SoloQuarry()
                f.setUp()
                c=CompanionTasks()
                target=dict(type="inventory",prefab=item,count=1,allow_search=False)
                plan=dict(goal="拾取",tasks=[dict(id="drops",priority=1,title="拾取",target=target)])
                drop=dict(kind="pickup",product=item,prefab=item,can_take=True,x=1,z=2,distance=2,guid=41)
                f.o["nearby"]=[drop]
                c.adopt(validate_plan(plan,f.row),f.o)
                t,op,args=c.next_action(f.o)
                self.assertEqual((op,args),("collect",dict(target_guid=41)))
                c.note_action(t,op,args)
                c.on_result(t["id"],dict(status="failed",reason="target_unavailable"),f.o)
                f.o.update(nearby=[drop,dict(drop,guid=42),dict(drop,guid=43,distance=4),
                                   dict(drop,guid=44,distance=11)],_team_claimed_guids=[42])
                self.assertEqual(c.next_action(f.o)[1:],("collect",dict(target_guid=43)))
                f.o["_team_claimed_guids"].append(43)
                self.assertEqual(c.next_action(f.o)[1],"needs_replan")

    def test_ground_items_and_claims(self):
        o=dict(world=dict(phase="day"),buddy=dict(prefab="wendy",health=110,hunger=44,free_slots=2),
               capabilities=["collect"],nearby=[dict(kind="pickup",product="silk",guid=4,distance=3,can_take=True)])
        self.assertEqual(nearby_loot(o,None),4)
        o["_team_claimed_guids"]=[4]
        self.assertIsNone(nearby_loot(o,None))
        o["nearby"]=[dict(kind="pickup",product="ice",guid=6,x=2,z=1,distance=2,can_take=True)]
        sweep=dict(products=("ice",),seen={5},rescans=1,until=float("inf"),left=1,x=2,z=2)
        self.assertEqual(_next_loot(o,sweep,{}),(6,False))
        o["escape"]=True
        self.assertEqual(_next_loot(o,sweep,{}),(None,False))

    def test_receipts_keep_evidence_without_payloads(self):
        with tempfile.TemporaryDirectory() as folder:
            db=Observer(Path(folder))
            try:
                db.log.parent.mkdir(parents=True)
                rows=[dict(timestamp_utc=utc(100),buddy_id="buddy1",event=k,action_id="a",
                           evidence=dict(prefab="spiderden",actor_hits=2,sister_hits=5,secret="hidden"),
                           stop_id="halt") for k in ("action_queued","task_stop","action_result")]
                db.log.write_bytes(("\n".join(map(json.dumps,rows))+"\n").encode())
                db.actions({"buddy1":[("map",100)]},111)
                d=[json.loads(s) for s, in db.conn.execute("select detail from events order by id")]
                self.assertEqual(d[1]["stop_id"],"halt")
                self.assertEqual(d[2]["evidence"]["sister_hits"],5)
                self.assertNotIn("hidden",str(d))
            finally:
                db.conn.close()

    def test_guide_fits_default_window(self):
        guide=solo_guide(Path(".agents/skills/play-dst"),"wendy")
        self.assertIn("hammer_guid",guide)
        self.assertLessEqual(len(guide),6000)
