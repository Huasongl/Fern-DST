"""Isolated trial, no game process and no live model."""
import json
import tempfile
import itertools
import sys
from unittest.mock import MagicMock, patch
from pathlib import Path
from unittest import TestCase
from team_capabilities.lab.review import Day, compose, stats, ROLES
from team_capabilities.lab.trial import next_day, night_due, render
from team_capabilities.lab import trial


def observed(role="wathgrithr", **changes):
    buddy = dict(prefab=role, inventory={"charcoal":1}, health=200,hunger=60,
                 sanity=90, in_light=True, dead=False)
    buddy.update(changes)
    return dict(buddy=buddy, world=dict(day=1,phase="night"))


class SoloLab(TestCase):
    def test_restore_only_same_dawn_observations_never_failed_attempt_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            cp=root/"dawn"
            rel=Path("Fern-DST/data/agent_memory/worlds/abc/world_graph.json")
            trial.dump(cp/"status.json",dict(world_id="abc",character="wendy",day=12,phase="day"))
            graph=dict(version=1,world_id="abc",cells=[dict(gx=1,gz=2)],products={},pois=[],
                       regrowth=dict(now=11.98,plants=[]),queue=["ignored"])
            trial.dump(root/"original"/rel,graph)
            def sync(name,role="wendy",day=12,world="abc",restore=True):
                return trial.dawn_map(root/name,cp,role,day,world,restore=restore)
            self.assertFalse(sync("fresh"))
            self.assertTrue(sync("original",restore=False))
            graph["cells"].append(dict(gx=3,gz=4))
            trial.dump(root/"original"/rel,graph)
            self.assertFalse(sync("original",restore=False))
            for args in (dict(role="wickerbottom"),dict(day=13),dict(world="xyz"),dict(world="..")):
                self.assertFalse(sync("fresh",**args))
            self.assertTrue(sync("fresh"))
            restored=trial.read(root/"fresh"/rel,{})
            self.assertEqual(restored["cells"],[dict(gx=1,gz=2)])
            self.assertNotIn("queue",restored)
            graph["regrowth"]["now"]=12.8
            trial.dump(cp/"observed-map.json",graph)
            self.assertFalse(sync("future"))

    def test_snapshot_replace_retries_transient_windows_locks_only(self):
        from team_capabilities.lab import review
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"status.json"
            path.write_text("previous",encoding="utf8")
            original=Path.replace
            calls=[]
            def locked(src,dest):
                calls.append(dest.read_text(encoding="utf8"))
                if len(calls)<3:
                    err=PermissionError()
                    err.winerror=5
                    raise err
                return original(src,dest)
            with patch.object(Path,"replace",locked),patch.object(review.time,"sleep"):
                review.write(path,"next")
            self.assertEqual(calls,["previous"]*3)
            self.assertEqual(path.read_text(encoding="utf8"),"next")
            with patch.object(Path,"replace",side_effect=PermissionError()) as replace:
                with self.assertRaises(PermissionError):
                    review.write(path,"unwritten")
                replace.assert_called_once()
            self.assertEqual(path.read_text(encoding="utf8"),"next")

    def test_acorn_meal_requires_actual_permission_and_escape_is_not_a_kill(self):
        from team_capabilities.lab.controller import _acorn_guidance
        for obs in ({},{"can_roast_acorn":False},{"can_roast_acorn":"false"}):
            self.assertNotIn("eat(acorn,1)",_acorn_guidance(obs))
        self.assertIn("eat(acorn,1)",_acorn_guidance({"can_roast_acorn":True}))
        d=Day("wathgrithr",1)
        for threat in ("spiderden","spiderden","unknown"):
            d.observe(dict(observed(),escape=dict(threat_prefab=threat)))
        row=d.review({})
        self.assertEqual(row["evaded"],["spiderden"])
        self.assertNotIn("death_source",row["end"])
        self.assertFalse(row["planning"])

    def test_solo_prompt_preserves_live_camp_deficits_and_prototype_gate(self):
        from team_capabilities.lab.controller import _camp_facts
        obs=observed("wendy",inventory=dict(charcoal=3,cutstone=1,rocks=5,twigs=7))
        def recipe(**needs):
            return dict(supported=True,can_prototype=False,ready=False,technology={"SCIENCE":1},
                        ingredients=[dict(prefab=k,count=v) for k,v in needs.items()])
        obs["recipes"]=dict(cookpot=recipe(cutstone=3,charcoal=6,twigs=6),
                            cutstone=recipe(rocks=3),firepit=dict(supported=False))
        row=dict(observation=obs)
        before=json.dumps(row)
        facts=_camp_facts(row)
        pot=facts["单件配方"]["cookpot"]
        self.assertEqual(pot["折算后还缺"],dict(rocks=1,charcoal=3))
        self.assertFalse(pot["can_prototype"])
        self.assertEqual(facts["单件配方"]["cutstone"]["折算后还缺"],{})
        self.assertNotIn("firepit",facts["单件配方"])
        self.assertNotIn("眼前空锅备选",facts)
        self.assertEqual(json.dumps(row),before)
        obs["recipes"]["cookpot"]["buffered"]=True
        self.assertEqual(_camp_facts(row)["单件配方"]["cookpot"]["折算后还缺"],{})

    def test_solo_meal_needs_observed_empty_pot_and_known_combination(self):
        from team_capabilities.lab.controller import _camp_facts
        obs=observed("wendy",inventory={"berries":3,"smallmeat":1})
        obs["capabilities"]=["cook_meal"]
        site=dict(id="building:42",prefab="cookpot",status="unconfirmed")
        obs["places"]=dict(buildings=[site])
        pot=dict(building_id=site["id"],items=[],phase="open",contents_known=True)
        meal=dict(product="meatballs",ingredients=["berries"]*3+["smallmeat"])
        obs["camp_work"]=dict(available=True,fixtures=[pot],meals=[meal])
        row=dict(observation=obs)
        self.assertNotIn("眼前空锅备选",_camp_facts(row))
        site["status"]="observed"
        self.assertEqual(_camp_facts(row)["眼前空锅备选"]["可做"]["ingredients"],meal["ingredients"])
        pot["contents_known"]=False
        self.assertNotIn("眼前空锅备选",_camp_facts(row))

    def test_web_contact_is_not_live_prey_and_torch_is_not_light(self):
        d=Day("wathgrithr",1)
        d.observe(observed())
        self.assertNotIn("web_samples",d.review({}))
        self.assertNotIn("torch_state",d.last)
        obs=observed(on_web=True,in_light=False)
        obs["enemies"]=[dict(prefab="spiderden",distance=3.29)]
        obs["equipment"]=[dict(prefab="torch",usable=True,equipped=True,fuel_percent=.197),
                          dict(prefab="torch",usable=False,equipped=False,fuel_percent=1)]
        d.observe(obs)
        row=d.review({})
        self.assertEqual(row["daily_scan"],{"den_distance":{"spiderden":3.29}})
        self.assertEqual(row["web_samples"],1)
        self.assertEqual(row["end"]["torch_state"],dict(usable=1,held=True,max_percent=19.7))
        self.assertIn("dark",row["failures"])

    def test_fire_contact_is_separate_from_temperature_and_unknown(self):
        d=Day("wendy",1)
        d.observe(observed("wendy",temperature=70))
        self.assertNotIn("taking_fire_damage",d.last)
        self.assertNotIn("fire_contact",d.review({})["signals"])
        d.observe(observed("wendy",temperature=57,taking_fire_damage=True))
        self.assertTrue(d.last["taking_fire_damage"])
        d.observe(observed("wendy",taking_fire_damage=False))
        self.assertFalse(d.last["taking_fire_damage"])
        self.assertIn("fire_contact",d.review({})["signals"])

    def test_construction_counts_only_committed_receipts_and_live_work(self):
        from team_capabilities.lab.summary import construction
        with tempfile.TemporaryDirectory() as tmp:
            lane=Path(tmp)
            log=lane/"attempts/123/Fern-DST/logs/companion_agent.jsonl"
            log.parent.mkdir(parents=True)
            events=[]
            for i,(op,args,result) in enumerate([
                    ("place",dict(recipe_id="researchlab"),"new_structure_observed"),
                    ("place",dict(recipe_id="campfire"),"new_structure_observed"),
                    ("place",dict(recipe_id="cookpot"),"building_arrived"),
                    ("deploy",dict(prefab="dug_berrybush"),"deployed"),
                    ("fertilize",{},"fertilized")]):
                tag=dict(action_id=str(i),timestamp_utc=f"2026-12-28T02:00:0{i}+00:00")
                events.append(dict(tag,event="action_queued",op=op,args=args))
                events.extend([dict(tag,event="action_result",status="completed",reason=result)]*2)
            log.write_text("".join(json.dumps(e)+"\n" for e in events)+"{",encoding="utf8")
            passed=[dict(run="123",at="2026-12-28T10:00:03+08:00")]
            self.assertEqual(construction(lane,passed,None),{"一本":1,"移栽浆果丛":1})
            self.assertEqual(construction(lane,passed,"123"),{"一本":1,"移栽浆果丛":1,"施肥":1})
            self.assertEqual(construction(lane,[],None),{})

    def test_harvest_matches_fertilized_plant_only_within_one_run(self):
        from team_capabilities.lab.summary import construction
        with tempfile.TemporaryDirectory() as tmp:
            lane=Path(tmp)
            def log(run, jobs):
                path=lane/"attempts"/run/"Fern-DST/logs/companion_agent.jsonl"
                path.parent.mkdir(parents=True)
                events=[]
                for n,(op,args,reason) in enumerate(jobs):
                    tag=dict(action_id=str(n),timestamp_utc=f"2026-12-28T02:00:0{n}+00:00")
                    events.append(dict(tag,event="action_queued",op=op,args=args))
                    events.extend([dict(tag,event="action_result",status="completed",reason=reason)]*2)
                path.write_text("".join(json.dumps(e)+"\n" for e in events),encoding="utf8")
            pick=("collect",dict(target_guid=18),"inventory_increased")
            log("123",[pick,("fertilize",dict(target_guid=18),"fertilized"),
                       ("collect",dict(target_guid=18,follow_guids=[19]),"inventory_increased"),
                       pick,("craft",dict(recipe_id="heatrock"),"inventory_increased"),pick])
            log("456",[pick])
            history=[dict(run="123",at="2026-12-28T10:00:04+08:00")]
            self.assertEqual(construction(lane,history,"456"),{"施肥":1,"施肥后同株采收":1,"暖石":1})

    def test_daily_opportunities_are_not_receipts(self):
        day=Day("wendy",1)
        tree=dict(status="ignitable")
        torch=dict(prefab="torch",usable=True)
        day.observe(dict(observed("wendy"),camp_work=dict(trees=[tree,tree]),equipment=[torch],
                         enemies=[dict(prefab="frog",distance=7)],
                         nearby=[dict(kind="pickup",prefab="charcoal",guid=5,distance=2,can_take=True),
                                 dict(kind="pick",product="cutgrass",distance=6,can_take=True)]))
        day.observe(dict(observed("wendy",hunger=5),enemies=[dict(prefab="frog",distance=8)],
                         camp_work=dict(trees=[tree])))
        row=day.review({})
        self.assertEqual(row["daily_scan"],dict(prey_distance={"frog":7},
                          charcoal_distance={"charcoal":2},material_distance={"cutgrass":6}))
        self.assertNotIn("first_pickup_opportunity",row)
        self.assertEqual(row["torch_tree_samples"],1)
        self.assertEqual(row["planning"],{})
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"events"
            events=[]
            for i,(op,recipe,reason) in enumerate([
                    ("ignite_tree",None,"tree_ignited"),("collect",None,"inventory_increased"),
                    ("craft","cutstone","inventory_increased"),("place","cookpot","new_structure_observed"),
                    ("fertilize",None,"fertilized"),("place","icebox","inventory_increased"),
                    ("ignite_tree",None,"tree_did_not_ignite")]):
                q=dict(action_id=str(i),event="action_queued",op=op,recipe_id=recipe,target_guid=5)
                r=dict(action_id=str(i),event="action_result",reason=reason,
                       status="failed" if i==6 else "completed")
                events.extend([q,q,r,r])
            path.write_text("\n".join(map(json.dumps,events)),encoding="utf8")
            self.assertEqual(stats(path,pickups=day.pickups),dict(attempt_ignite_tree=2,receipt_tree_ignited=1,
                             pickup_receipt_charcoal=1,crafted_cutstone=1,built_cookpot=1,receipt_fertilized=1))

    def test_harvest_is_distinct_from_pickup_and_meat(self):
        nearby = [dict(kind="pick", product="berries", can_take=True, distance=13.5, guid=77),
                  dict(kind="pick", product="berries", can_take=False, distance=1),
                  dict(kind="pickup", prefab="seeds", can_take=True, distance=2)]
        for role in ("wendy", "wickerbottom", "wathgrithr"):
            day = Day(role,1)
            day.observe(dict(observed(role,hunger=0), nearby=nearby))
            scene = day.review({})["lowest_hunger_scene"]
            self.assertEqual(scene["harvest_distance"], {} if role=="wathgrithr" else {"berries":13.5})
            self.assertEqual(scene["pickup_distance"], {} if role=="wathgrithr" else {"seeds":2})

    def test_first_live_hunger_low_keeps_only_observed_food_choices(self):
        d=Day("wathgrithr",1)
        d.observe(dict(observed(hunger=22),nearby=[dict(prefab="meat",kind="pickup",can_take=True,distance=3)]))
        prey=[dict(prefab="perd",distance=9,guid=1),dict(prefab="perd",distance=4,guid=2),
              dict(prefab="other",distance=1),dict(prefab="rabbit",distance=float("nan"))]
        drops=[dict(prefab="monstermeat",distance=2,kind="pickup",can_take=True),
               dict(prefab="smallmeat",distance=1,kind="pickup",can_take=False)]
        foods=[dict(prefab="drumstick",count=1,health_delta=-1,guid=5),dict(prefab="other",count=2)]
        d.observe(dict(observed(hunger=0),enemies=prey,nearby=drops,foods=foods))
        d.observe(observed(hunger=0))
        d.observe(observed(hunger=0,dead=True,health=0))
        s=d.review({})["lowest_hunger_scene"]
        first=d.review({})["first_pickup_opportunity"]
        self.assertEqual((first["hunger"],first["pickup_distance"]),(22,{"meat":3}))
        self.assertEqual(s["health"],200)
        self.assertEqual(s["prey_distance"],{"perd":4})
        self.assertEqual(s["pickup_distance"],{"monstermeat":2})
        self.assertEqual(s["carried_edible"],[dict(prefab="drumstick",count=1,health_delta=-1)])
        d=Day("wathgrithr",1)
        d.observe(observed())
        self.assertNotIn("prey_distance",d.review({})["lowest_hunger_scene"])

    def test_long_day_retains_early_loss_and_only_selected_supplies(self):
        from team_capabilities.lab import review
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            rows=[dict(day=5,phase="night",health=200,sanity=150,hunger=10,tasks=[])]
            for i in range(32):
                rows.append(dict(day=6,phase="day",health=100 if i else 105,sanity=26 if i else 36,
                                 hunger=i,tasks=[],inventory={"log":4,"plantmeat":int(i==0),"other":1}))
            (root/"frames.jsonl").write_text("".join(json.dumps(r)+"\n" for r in rows),encoding="utf8")
            with patch("team_capabilities.lab.controller.codex_command",return_value=["mock"]), \
                 patch.object(review.subprocess,"run",return_value=MagicMock(stdout=b"{}")) as run:
                review.reflect(root,{"day":6},[])
            data=json.loads(run.call_args.kwargs["input"].decode().splitlines()[-1])
            self.assertEqual(len(data["changes"]),24)
            losses=data["largest_observed_losses"]
            self.assertEqual((losses["health"]["loss"],losses["sanity"]["loss"]),(5,10))
            self.assertEqual(losses["sanity"]["before"]["supplies"],{"log":4,"plantmeat":1})
            self.assertEqual(losses["sanity"]["after"]["supplies"],{"log":4})

    def test_leafy_meat_is_food_and_roast_requests_do_not_prove_cooking(self):
        for food in ("plantmeat","plantmeat_cooked","monstermeat","cookedmonstermeat"):
            d=Day("wathgrithr",1)
            d.observe(observed(hunger=12,inventory={food:1}))
            self.assertNotIn("no_meat",d.review({})["signals"])
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"log"
            events=[dict(event="action_queued",action_id="a",op="eat",roast_requested=True)]
            for key,item in (("a","plantmeat"),("a","plantmeat"),("b","plantmeat_cooked"),
                             ("c","monstermeat"),("d","cookedmonstermeat"),("e","drumstick_cooked")):
                events.append(dict(event="action_result",action_id=key,status="completed",reason="food_eaten",eaten_prefab=item))
            path.write_text("".join(json.dumps(e)+"\n" for e in events),encoding="utf8")
            self.assertEqual(stats(path,0),dict(ate_plantmeat=1,ate_plantmeat_cooked=1,
                                              ate_monstermeat=1,ate_cookedmonstermeat=1,
                                              receipt_food_eaten=5,ate_drumstick_cooked=1,ate_after_roast_request=1))

    def test_ground_food_and_receipts_require_distinct_observations(self):
        d=Day("wathgrithr",1)
        d.observe(dict(observed(),nearby=[dict(guid=i,kind="pickup",prefab=item,can_take=i!=3)
                      for i,item in enumerate(("monstermeat","beardhair","meat","other"),1)]))
        self.assertEqual(d.review({})["ground_items_seen"],["beardhair","monstermeat"])
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"log"
            events=[]
            for idx,guid in enumerate((1,1,2,3,4)):
                events.append(dict(event="action_queued",action_id=str(idx),op="collect",target_guid=guid))
                result=dict(event="action_result",action_id=str(idx),status="completed" if idx else "failed",
                            reason="inventory_increased")
                events.extend([result,result])
            path.write_text("".join(json.dumps(e)+"\n" for e in events),encoding="utf8")
            self.assertEqual(stats(path,pickups=d.pickups),dict(pickup_receipt_monstermeat=1))
            self.assertFalse(stats(path,pickups=Day("wathgrithr",2).pickups))

    def test_identify_prey_only_for_matching_observed_kill(self):
        d=Day("wathgrithr",1)
        d.observe(dict(observed(),enemies=[dict(guid=15,prefab="rabbit"),dict(guid=50,prefab="frog")]))
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"log"
            with path.open("w",encoding="utf8") as f:
                for i,guid in enumerate((15,31,50)):
                    print(json.dumps(dict(event="action_queued",action_id=str(i),op="attack",target_guid=guid)),file=f)
                    result=dict(event="action_result",action_id=str(i),status="completed" if i<2 else "failed",
                                reason="target_killed" if i<2 else "target_unavailable")
                    print(json.dumps(result),file=f)
                    print(json.dumps(result),file=f)
            self.assertEqual(stats(path,0,d.targets),dict(killed_rabbit=1,receipt_target_killed=2))
            self.assertEqual(stats(path,0,Day("wathgrithr",2).targets),dict(receipt_target_killed=2))

    def test_cooking_fire_and_receipts_only_report_local_evidence(self):
        d=Day("wathgrithr",1)
        d.observe(observed())
        self.assertNotIn("cooking_fire",d.last)
        scan=dict(available=True, targets=[dict(prefab="coldfire",distance=1,lit=True),
            dict(prefab="firepit",distance=6,lit=False),
            dict(prefab="campfire",distance=3.001,lit=True,fuel_percent=.24)])
        d.observe(dict(observed(temperature=39.3),refueling=scan))
        self.assertEqual(d.last["cooking_fire"],dict(distance=3,within_three=False,lit=True,fuel_percent=24))
        self.assertEqual(d.last["temperature"],39.3)
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"log"
            def receipt(key,reason,status="completed"):
                return json.dumps(dict(event="action_result",action_id=key,status=status,reason=reason))+"\n"
            path.write_text(receipt("p","food_eaten"),encoding="utf8")
            offset=path.stat().st_size
            with path.open("a",encoding="utf8") as f:
                f.write(receipt("q","food_eaten")*2+receipt("r","need_lit_fire","failed")+receipt("s","unknown"))
            self.assertEqual(stats(path,offset),dict(receipt_food_eaten=1,receipt_need_lit_fire=1))

    def test_ghost_loses_bridge_but_death_requires_engine_confirmation(self):
        e=MagicMock()
        prev=dict(hunger=0,health=2,sanity=79,inventory={"meat":1},in_light=True)
        for dead,role,day in [(False,"wathgrithr",3),(True,"wendy",3),(True,"wathgrithr",2)]:
            e.status.return_value=dict(dead=dead,day=day,character=role,phase="night")
            self.assertIsNone(trial.terminal_observation(e,"wathgrithr",3,prev))
        e.status.return_value=dict(dead=True,day=3,character="wathgrithr",phase="night")
        d=Day("wathgrithr",3)
        d.observe(trial.terminal_observation(e,"wathgrithr",3,prev))
        self.assertEqual(d.review({})["failures"],["dead","starved"])
        self.assertEqual(prev["health"],2)

    def test_hungry_wigfrid_trap_does_not_invalidate_plan(self):
        from team_capabilities.planning.buddy_advisor_bridge import validate_plan_firewall
        obs=observed(hunger=40,inventory={"meat":4,"spear_wathgrithr":1,"wathgrithrhat":1})
        row=dict(observation=obs,interaction={"mode":"autonomous"})
        plan=dict(tasks=[dict(target=dict(type="inventory",recipe_id="trap",count=1))])
        warnings=validate_plan_firewall(plan,row)
        self.assertIn("trap_opportunity_cost",{w["rule"] for w in warnings})
        self.assertEqual(len(plan["tasks"]),1)

    def test_twenty_evenings_and_recovery(self):
        """Exercise the real supervisor's worker loop with a deterministic clock."""
        with tempfile.TemporaryDirectory() as temp:
            lane=Path(temp)
            history=[]
            for failed in (True,False):
                attempt=lane/("one" if failed else "two")
                attempt.mkdir()
                engine, controller=MagicMock(), MagicMock()
                ctl=controller.LabController.return_value
                ctl.error=None
                ctl.snapshot.return_value={}
                server=engine.LabEngine.return_value
                server.proc.poll.return_value=None
                first=dict(day=1,phase="day",dead=False)
                server.start.return_value=server.restore.return_value=first
                frames=iter((i,phase) for i in range(1,21) for phase in ("day","night"))
                def observe(*args):
                    number, phase=next(frames)
                    if phase=="night":
                        with (attempt/"controller.jsonl").open("a") as f:
                            f.write('{"event":"model_start"}\n{"event":"model_ok"}\n{"event":"board","source":"model"}\n')
                    o=observed(in_light=not failed)
                    o["world"].update(day=number,phase=phase,seconds_until_next_phase=40,
                                      phase_duration_seconds=dict(night=60))
                    server.status.return_value=dict(day=number,character="wathgrithr",dead=False)
                    return dict(state=dict(companion=o))
                server.bridge.member_call.side_effect=observe
                with patch.dict(sys.modules,{"team_capabilities.lab.controller":controller,
                                             "team_capabilities.lab.engine":engine}), \
                     patch.object(trial,"reflect",return_value={"next":"优先核对火把耐久。"}), \
                     patch.object(trial.time,"monotonic",side_effect=itertools.count(100)):
                    rc=trial.run("wathgrithr",lane,attempt,history,not failed)
                server.stop.assert_called_once()
                ctl.stop.assert_called_once()
                if failed:
                    self.assertEqual(rc,10)
                    self.assertIn("夜间实测脚下无光",(lane/"guide.md").read_text(encoding="utf8"))
                    self.assertFalse(history[0]["passed"])
                else:
                    self.assertEqual(rc,0)
                    server.restore.assert_called_once_with(1)
                    self.assertEqual(server.checkpoint.call_count,20)
                    self.assertEqual(server.pause.call_count,20)
                    self.assertEqual(server.resume.call_count,19)
                    self.assertEqual(history[1]["attempt"],2)
                    self.assertEqual(sum(int(r["passed"]) for r in history),20)
                    self.assertEqual(json.loads((lane/"status.json").read_text())["phase"],"complete")

    def test_extension_uses_dawn_not_unreliable_night_lighting(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            lane=root/"wendy"
            attempts=lane/"attempts"
            snapshots=lane/"engine"/"checkpoints"
            history=[]
            for n in range(1,11):
                d=Day("wendy",n)
                d.observe(dict(observed("wendy"),world=dict(day=n,phase="night")))
                history.append(dict(d.review(dict(model_ok=1,model_start=1,board_model=1)),run="123",attempt=1))
            trial.dump(snapshots/"night-10"/"status.json",dict(run="123",phase="night"))
            trial.dump(snapshots/"10"/"status.json",dict(phase="day"))
            for expected in (10,11):
                trial.dump(lane/"reviews.json",history)
                if expected==11:
                    trial.dump(snapshots/"11"/"status.json",dict(phase="day"))
                with patch.object(trial,"ROOT",root),patch.object(trial,"run",return_value=0) as start, \
                     patch.object(sys,"argv",["trial","wendy","--worker",str(expected)]):
                    self.assertEqual(trial.main(),0)
                self.assertEqual(next_day(start.call_args.args[3]),expected)
                self.assertTrue(start.call_args.args[4])
                self.assertEqual((attempts/str(expected)/"interrupted-night.json").exists(),expected==10)

    def test_starting_guide_is_role_specific(self):
        for role,term in zip(ROLES, ("矿区","我不能睡觉","阿比盖尔")):
            guide = compose(role,[])
            self.assertIn(term,guide)
            self.assertNotIn("references/",guide)
            self.assertNotIn("四人",guide)
        self.assertNotIn("阿比盖尔",compose("wickerbottom",[]))

    def test_first_pot_discounts_bricks_and_never_assumes_placement(self):
        from team_capabilities.lab.summary import first_pot,summary
        bag=dict(charcoal=4,rocks=5,cutstone=1,twigs=6)
        self.assertEqual(first_pot(bag,{}),"缺木炭 × 2、原石 × 1")
        bag.update(charcoal=6,rocks=6)
        self.assertIn("待做 2 块石砖",first_pot(bag,{}))
        bag.update(cutstone=3,rocks=0)
        self.assertIn("待核实",first_pot(bag,{}))
        self.assertEqual(first_pot({},{"锅":1}),"已有建锅回执")
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            lane=root/"wendy"
            trial.dump(lane/"reviews.json",[dict(day=1,passed=False,end=dict(inventory=bag),planning={})])
            trial.dump(lane/"status.json",dict(day=1,phase="loading"))
            self.assertIn("|温蒂|暂无|?|?|?|?|等背包更新|",summary(root))

    def test_old_dawn_recovers_only_time_stamped_accepted_resource_hints(self):
        with tempfile.TemporaryDirectory() as root:
            lane=Path(root)
            cp=lane/"engine/checkpoints/3"
            trial.dump(cp/"status.json",dict(day=3,phase="day",world_id="map1",
                                             character="wickerbottom",x=-10,z=0))
            binding=lane/"engine/bound-world.txt"
            binding.write_text("map1",encoding="utf8")
            def plant(x,seen,status="ripe"):
                return dict(product="cutgrass",x=x,z=2,seen=seen,status=status)
            path=lane/"attempts/123/Fern-DST/data/agent_memory/worlds/map1/world_graph.json"
            graph=dict(version=1,world_id="map1",regrowth=dict(plants=[
                plant(4,2.3),plant(6,2.4),plant(32,3.1),plant(44,2.98),plant(48,1.12),plant(210,2.1),
                plant(78,2.1),plant(78,2.6,"growing"),plant(99,None),plant(100,2)]),
                pois=[dict(prefab="pond",x=-55,z=0,fish_seen=2.2,fish_left=8),
                      dict(prefab="pond",x=-25,z=0),dict(prefab="pond",x=-90,z=0,fish_seen=3.2)])
            trial.dump(path,graph)
            row=dict(role="wickerbottom",run="123",day=2,passed=True)
            history=[dict(row,day=1,passed=False),row,dict(row,day=3,passed=False)]
            sites=lambda:trial.past_food_sites(lane,"wickerbottom",history)
            self.assertEqual(sites(),[("cutgrass",4,2,2),("pond",-55,0,2)])
            self.assertFalse(trial.past_food_sites(lane,"wendy",history))
            trial.dump(path,dict(graph,world_id="map2"))
            self.assertFalse(sites())
            trial.dump(path,graph)
            trial.dump(cp/"observed-map.json",{})
            self.assertFalse(sites())

    def test_revisit_berry_patch_without_importing_failed_day_or_stale_crop(self):
        with tempfile.TemporaryDirectory() as root:
            lane=Path(root)
            cp=lane/"engine/checkpoints/4"
            trial.dump(cp/"status.json",dict(day=4,phase="day",world_id="map1",
                                             character="wickerbottom",x=0,z=0))
            (lane/"engine/bound-world.txt").write_text("map1",encoding="utf8")
            path=lane/"attempts/123/Fern-DST/data/agent_memory/worlds/map1/world_graph.json"
            def plant(x,t,due):
                return dict(product="berries",x=x,z=0,status="growing",seen=t,due=due)
            trial.dump(path,dict(version=1,world_id="map1",regrowth=dict(plants=[
                plant(10,2.4,3.9),plant(15,2.4,3),plant(17,2.4,3),plant(16,2.4,5),
                plant(13,1.4,3),plant(14,3.88,3.9),plant(210,2.4,3)])))
            row=dict(role="wickerbottom",run="123",day=2,passed=True)
            history=[dict(row,day=1,passed=False),row,dict(row,day=3)]
            sites=lambda:trial.past_food_sites(lane,"wickerbottom",history,clusters=True)
            snapshot=dict(version=1,world_id="map1",regrowth=dict(now=4,plants=[plant(10,3.95,6)]))
            trial.dump(cp/"observed-map.json",snapshot)
            self.assertEqual(sites(),[(15,0,2,15,2)])
            trial.dump(cp/"observed-map.json",dict(snapshot,world_id="other"))
            self.assertFalse(sites())

    def test_restored_landmarks_require_same_world_and_accepted_observation(self):
        with tempfile.TemporaryDirectory() as root:
            lane=Path(root)
            (lane/"engine").mkdir()
            binding=lane/"engine/bound-world.txt"
            binding.write_text("world_a",encoding="utf8")
            run=lane/"attempts/123/Fern-DST"
            trial.dump(run/"data/agent_memory/worlds/world_a/world_graph.json",{})
            def sample(second, prefab="firepit", status="observed", x=1.234, buddy="buddy1"):
                return json.dumps(dict(timestamp_utc=f"2026-12-28T00:00:0{second}+00:00",
                                       event="observation",buddy_id=buddy,
                                       recent_buildings=[dict(status=status,x=x,z=3,prefab=prefab,id="old")]))
            trial.write(run/"logs/companion_agent.jsonl","\n".join([
                sample(0),sample(1,x=1.2339),sample(2,"tent"),sample(3,"tent","missing"),
                sample(3,"researchlab","unconfirmed"),sample(3,"icebox",buddy="buddy2"),
                sample(3,"other"),sample(3,x=float("inf")),sample(5,"cookpot"),"{"]))
            row=dict(role="wendy",run="123",at="2026-12-28T00:00:04+00:00",passed=True)
            self.assertEqual(trial.observed_sites(lane,"wendy",[row]),[("firepit",1.2,3)])
            self.assertFalse(trial.observed_sites(lane,"wendy",[dict(row,passed=False),dict(row,interrupted=True)]))
            self.assertFalse(trial.observed_sites(lane,"wickerbottom",[row]))
            binding.write_text("world_b",encoding="utf8")
            self.assertFalse(trial.observed_sites(lane,"wendy",[row]))

    def test_prior_day_evidence_excludes_rerolled_and_interrupted_attempts(self):
        day=Day("wathgrithr",1)
        day.observe(dict(observed(),structures=[dict(prefab="researchlab"),dict(prefab="private")]))
        row=day.review({"killed_rabbit":6})
        lost=dict(row,day=2,passed=False,buildings_seen=["cookpot"],planning={"killed_rabbit":1})
        skipped=dict(row,day=2,interrupted=True,buildings_seen=["icebox"])
        guide=compose("wathgrithr",[row,lost,skipped,dict(lost,role="wendy")])
        self.assertIn("日子见过 researchlab。",guide)
        self.assertIn("上一通过日有 6 次猎兔",guide)
        self.assertIn("今天有 1 次未通过。上轮回执包括击杀兔子 1。",guide)
        self.assertNotIn("今天有",compose("wathgrithr",[row,lost,dict(row,day=2)]))

    def test_retry_meals_count_runs_not_servings_and_den_is_not_prey(self):
        from team_capabilities.lab.review import prior_evidence
        scan=dict(den_distance={"spiderden":1.55})
        failed=dict(role="wathgrithr",day=1,passed=False,daily_scan=scan,
                    planning={"ate_drumstick_cooked":2,"ate_other":1})
        other=dict(failed,planning={},daily_scan=dict(scan,prey_distance={"spider":3}))
        note=" ".join(prior_evidence("wathgrithr",[failed,other,dict(failed,interrupted=True),
                                                dict(failed,day=2),dict(failed,role="wendy")]))
        self.assertIn("drumstick_cooked 1",note)
        self.assertNotIn("other",note)
        self.assertIn("已有 1 轮靠近蜘蛛巢",note)

    def test_targeted_rabbit_king_and_intercept_receipts_are_distinct(self):
        day=Day("wathgrithr",1)
        king=dict(prefab="rabbitking_aggressive",targeting_buddy=False)
        day.observe(dict(observed(),enemies=[king]))
        self.assertNotIn("rabbitking",day.review({})["signals"])
        day.observe(dict(observed(),enemies=[dict(king,targeting_buddy=True)]))
        self.assertIn("rabbitking",day.review({})["signals"])
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"actions"
            q=dict(event="action_queued",op="collect",action_id="a")
            r=dict(event="action_result",status="interrupted",action_id="a",reason="enemy_targeting")
            path.write_text("\n".join(json.dumps(x) for x in [q,r,r,dict(r,action_id="b")]),encoding="utf8")
            self.assertEqual(stats(path),{"receipt_enemy_targeting":1})

    def test_no_blind_pass(self):
        d=Day("wathgrithr",1)
        with self.assertRaises(ValueError):
            d.observe(observed(role="wendy"))
        d.observe(observed(in_light=None))
        with self.assertRaises(ValueError):
            d.review({})
        d.observe(observed(health=0, dead=True))
        row=d.review({})
        self.assertIn("dead",row["failures"])
        self.assertEqual(next_day([row]),1)
        d=Day("wathgrithr",1)
        d.observe(observed(in_light=False))
        self.assertFalse(d.review({})["passed"])
        d.observe(observed(hunger=7))
        new=d.review({})
        self.assertTrue(new["passed"])
        self.assertEqual(next_day([row,new]),2)
        self.assertIn("no_meat",new["signals"])
        with self.assertRaises(RuntimeError):
            next_day([new,new])

    def test_failure_notes_follow_actual_player(self):
        d=Day("wathgrithr",1)
        d.observe(observed(),dict(tasks=[
            dict(id="eat",status="blocked",target=dict(type="eat")),
            dict(id="mine",status="blocked",target=dict(prefab="goldnugget"),depends_on=["eat"])]))
        row=d.review({})
        row["attempt"]=1
        row["analysis"]={"next":"bad raw data -112,33"}
        self.assertIn("locked",row["signals"])
        self.assertIn("进食卡采矿",render("wathgrithr",[row]))
        a=compose("wathgrithr",[row,row])
        self.assertIn("观察到 2 轮",a)
        self.assertNotIn("bad raw",a)
        self.assertNotIn("进食受阻曾",compose("wendy",[row]))
        self.assertNotIn("pot",row["signals"])

    def test_sister_hits_do_not_carry_over_between_days(self):
        d=Day("wendy",1)
        for count in (8,8):
            d.observe(dict(observed("wendy"),sister_ready=True,sister_combat_hits=count))
        self.assertNotIn("assisted",d.review({})["signals"])
        for count in (10,10,0,1):
            d.observe(dict(observed("wendy"),sister_combat_hits=count))
        self.assertIn("assisted",d.review({})["signals"])
        self.assertEqual(d.last["sister_hits_today"],3)

    def test_full_pack_is_distinct_from_missing_slot_evidence(self):
        d=Day("wathgrithr",1)
        d.observe(observed())
        self.assertNotIn("free_slots",d.last)
        d.observe(observed(free_slots=0))
        self.assertEqual(d.review({})["end"]["free_slots"],0)

    def test_own_role_evidence(self):
        d=Day("wendy",1)
        d.observe(observed("wendy"))
        self.assertNotIn("alone",d.review({})["signals"])
        d.observe(dict(observed("wendy"),sister_ready=True))
        self.assertIn("sister",d.review({})["signals"])
        d=Day("wickerbottom",1)
        d.observe(observed("wickerbottom",sanity=15))
        d.observe(observed("wickerbottom",sanity=20))
        self.assertIn("mind", d.review({})["signals"])
        self.assertIn("calm", d.review({})["signals"])

    def test_review_time_and_counts(self):
        w=dict(phase="night",phase_duration_seconds=dict(night=60),seconds_until_next_phase=46)
        self.assertFalse(night_due(w,90))
        self.assertTrue(night_due(dict(w,seconds_until_next_phase=45),5))
        self.assertFalse(night_due(dict(w,phase="day"),100))
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"events"
            path.write_bytes(b'{"event":"model_ok"}\n')
            offset=path.stat().st_size
            with path.open("ab") as f:
                for event,src in (("model_start",None),("model_ok",None),("board","model"),("board","local")):
                    f.write((json.dumps(dict(event=event,source=src))+"\n").encode())
            self.assertEqual(stats(path,offset),dict(model_start=1,model_ok=1,board_model=1,board_local=1))
