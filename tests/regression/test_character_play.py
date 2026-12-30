"""Exercise the actual planning prompt offline, including persistent sessions."""
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from mcp_agent import external_backends
from team_capabilities.camp.goal_queue import GoalQueue
from team_capabilities.planning.model_backend import BASE, backend_class
from team_capabilities.runtime.buddy_config import for_roster, load_config
from .test_squad4_handoff_and_evening import make_squad4, sync_household


class CharacterPlay(TestCase):
    def setUp(self):
        self.rows = make_squad4()
        self.first = self.rows["buddy1"]
        self.actor = self.first["observation"]["buddy"]
        self.actor["prefab"] = "wathgrithr"
        self.rows["buddy4"]["observation"]["buddy"]["prefab"] = "wendy"
        self.world = self.first["observation"]["world"]["world_id"]
        self.first["hunting_regions"] = [dict(world_id=self.world,kind="Rocky",x=218,z=2)]
        self.queue = GoalQueue()
        self.backend = backend_class(external_backends)("codex")
        local = self.backend.local
        local.cfg = for_roster(load_config(BASE/"team_config.example.json"),self.rows)
        local.world_id, local.path = self.world, None

    def prompt(self, session=None):
        sync_household(self.rows,100)
        self.queue.begin(self.world,self.rows)
        self.queue.observe(self.rows,SimpleNamespace(overnight={}))
        ctx = dict(members=self.rows,request_ids=["buddy1"],
                   interaction=self.first["interaction"],long_term_goal="test")
        with patch("team_capabilities.planning.buddy_advisor_bridge.emit_spectator_lines"):
            prompt = self.backend._build_companion_prompt(ctx,session)
        self.assertIn("duration uses game days", prompt)
        key, value = self.backend.local.pending_guide_hash
        self.backend._guide_hashes[key] = (session or "existing", value)
        data, _ = json.JSONDecoder().raw_decode(prompt[prompt.index('{"分工原则"'):])
        for stale in ("肥鱼东","饱食≥50%且","向西逐段","优先派温蒂去沙漠"):
            self.assertNotIn(stale,prompt)
        for stale in ("不主动点燃树木","模型严禁主动烧树","烧炭由阿吉","模型禁点火"):
            self.assertNotIn(stale,prompt)
        self.assertNotIn("专家顾问",data["本轮生存建议"]["buddy1"])
        return data

    def test_complete_guide_on_new_session_and_change_only(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "guide.md"
            self.backend.local.cfg.update(guide_file=str(path), guide_max_chars=6000)
            body = "前文" * 5100 + "\n> 本局目标：双田试种\n末尾也重要"
            path.write_text(body, encoding="utf8")
            guide = self.prompt()["自主生存指南"]
            self.assertTrue(guide.endswith(body))
            self.assertEqual(guide.count("## 开荒与装备"), 1)
            resumed = self.prompt("existing")
            self.assertNotIn("自主生存指南", resumed)
            self.assertEqual(resumed["本局要点"], ["本局目标：双田试种"])
            self.assertIn("末尾也重要", self.backend.local.full_prompt)
            self.assertIn("自主生存指南", self.prompt("another"))
            path.write_text(body + "新线索", encoding="utf8")
            self.assertTrue(self.prompt("another")["自主生存指南"].endswith("新线索"))
            self.assertNotIn("自主生存指南", self.prompt("another"))
            self.assertIn("自主生存指南", self.prompt())

    def test_roundtrip_compact_items_and_task_status(self):
        from team_capabilities.planning.buddy_prompt_budget import _uniform_rows
        records = [dict(id=i, target={"name":"含 空格"}, done=False) for i in range(5)]
        packed = _uniform_rows(records)
        self.assertEqual([dict(zip(packed["columns"], row)) for row in packed["rows"]], records)
        records[-1]["urgent"] = True
        self.assertIs(_uniform_rows(records), records)

    def test_compact_recipes_preserve_live_flags_and_costs(self):
        from team_capabilities.planning.buddy_prompt_budget import pack_project_recipes
        recipes = {k: dict(known=True, ready=False, can_prototype=False, 折算后还缺={"log":i})
                   for i,k in enumerate(["farm_plow_item","heatrock","cookpot"])}
        before = json.dumps(recipes)
        result = pack_project_recipes({"单件配方":recipes})["单件配方"]
        decoded = [dict(zip(result["columns"],row)) for row in result["rows"]]
        self.assertEqual({r.pop("prefab"):r for r in decoded},recipes)
        self.assertEqual(json.dumps(recipes),before)

    def test_guide_survives_join_leave_and_character_change(self):
        self.actor["prefab"] = "wickerbottom"
        self.prompt()
        away = self.rows.pop("buddy4")
        for prefab in ("wickerbottom", "wendy", "wilson"):
            self.actor["prefab"] = prefab
            plan = self.prompt("existing")
            guide = plan["自主生存指南"]
            self.assertEqual(guide.count("## 开荒与装备"), 1)
            self.assertEqual("薇克巴顿的园艺量产循环" in guide, prefab == "wickerbottom")
            self.assertEqual("温蒂的营地复盘" in guide, prefab == "wendy")
            self.assertEqual(set(plan["开荒与交接"]), set(self.rows))
            self.assertNotIn("自主生存指南", self.prompt("existing"))
        self.rows["buddy4"] = away
        self.assertIn("自主生存指南", self.prompt("existing"))
        self.rows = {"buddy1": self.first}
        solo = self.prompt("existing")
        self.assertIn("开荒与装备", solo["自主生存指南"])
        self.assertNotIn("队伍独立决策", solo["自主生存指南"])
        self.assertNotIn("开荒与交接", solo)

    def test_surplus_is_verified_and_capped_at_need_and_inventory(self):
        from team_capabilities.planning.solo_build import expedition_facts
        rows = {k: self.rows[k] for k in ("buddy1","buddy2","buddy3")}
        self.actor["inventory"] = {}
        self.first["observation"]["recipes"] = {"farm_hoe":dict(supported=True,
            ingredients=[dict(prefab="flint",count=2)])}
        for k in ("buddy2", "buddy3"):
            rows[k]["observation"]["buddy"]["inventory"] = dict(flint=1)
        accounts = {k: dict(verified=k=="buddy2", available=dict(flint=6)) for k in rows}
        def offers():
            return expedition_facts(rows, dict(members=accounts))["buddy1"]["单件可补未交接"]["farm_hoe"]
        self.assertEqual(offers(), {"buddy2":{"flint":1}})
        accounts["buddy3"]["verified"] = True
        self.assertEqual(offers(), {"buddy2":{"flint":1},"buddy3":{"flint":1}})
        self.assertEqual(self.actor["inventory"], {})

    def test_duo_farm_in_both_persistent_views(self):
        self.rows = {k:self.rows[k] for k in ("buddy1","buddy2")}
        a,b = (row["observation"] for row in self.rows.values())
        a["buddy"].update(prefab="wickerbottom", inventory=dict(seeds=7,cutgrass=5))
        b["buddy"].update(prefab="wendy", inventory=dict(seeds=1,cutgrass=4))
        a.update(capabilities=["farm_plot"],farm=dict(fields=0,field_view="full",near_home=True),
                 recipes=dict(farm_plow_item=dict(supported=True,ingredients=[dict(prefab="cutgrass",count=6)])))
        self.backend.local.cfg.update(duo_wendy=True,duo_host="buddy1")
        data = self.prompt()
        review = data["建家核对"]["农耕验收"]
        self.assertNotIn("到期未核实", review)
        self.assertNotIn("下个检查", review)
        self.assertEqual(review["队友另持未交接"]["seeds"],1)
        self.assertEqual(review["育种"]["tomato"]["整批双田缺种"],8)
        self.assertEqual(data["队伍农田"]["buddy1"]["如需开田"]["耕作者再做一台缺"],dict(cutgrass=1))
        self.first["observation"], self.rows["buddy2"]["observation"] = b,a
        a["farm"].update(field_view="none",verified=dict(last_seen_fields=0,last_seen_day=4))
        a["buddy"]["inventory"]["farm_plow_item"]=1
        self.backend.local.cfg.update(duo_host="buddy2")
        swapped = self.prompt("existing")
        other = swapped["队伍农田"]["buddy2"]
        self.assertEqual(other["耕作者"],"buddy2")
        self.assertEqual(other["耕地机"],"已携带")
        self.assertNotIn("如需开田",other)
        self.assertEqual(swapped["开荒与交接"]["buddy1"]["随身种子"]["seeds"],1)
        self.assertEqual(other["上次目视"]["田块"],0)
        self.assertNotEqual(other["当前田块"],0)
        a["farm"].update(field_view="partial",plants=1,dry=1,verified=dict(
            last_seen_day=5,last_seen_fields=1,last_seen_counts={"onion":1,"dragonfruit":1}))
        partial=self.prompt("existing")["队伍农田"]["buddy2"]
        self.assertEqual(partial["仅可见部分"]["plants"],1)
        self.assertEqual(partial["上次目视"]["品种"]["onion"],1)
        self.assertNotIn("田况",partial)

    def test_wickerbottom_solo_current_facts_follow_character(self):
        from team_capabilities.execution.buddy_action_validator import validate_action
        self.rows = {"buddy1": self.first}
        self.actor.update(prefab="wickerbottom", inventory={"papyrus":1, "cutreeds":2})
        o = self.first["observation"]
        o.update(capabilities=["farm_plot", "use_inventory_item"],
                 farm=dict(options=[dict(id="pick_31", action="farm_pick")],
                           nursery=dict(full=True,ready=2,barren=1)),
                 foods=[dict(prefab="berries",count=2,freshness="stale",hunger_delta=2.5)],
                 library=dict(books=[dict(uses=3)],garden=dict(candidates=2),fresh_caps={"blue_cap":1}))
        def recipe(**needs):
            return dict(supported=True,can_prototype=True,
                        ingredients=[dict(prefab=p,count=n) for p,n in needs.items()])
        o["recipes"] = dict(cookpot=recipe(charcoal=6),researchlab=recipe(goldnugget=1),
                            papyrus=recipe(cutreeds=4),book_horticulture=recipe(papyrus=2,seeds=5,poop=5))
        act = dict(type="farm_plot",plot_id="pick_31")
        self.assertTrue(validate_action(act,slot="buddy1",obs=o)["ok"])
        self.assertFalse(validate_action(dict(act,plot_id="pick_32"),slot="buddy1",obs=o)["ok"])
        self.assertFalse(validate_action(act,slot="buddy1",obs=dict(o,buddy=dict(prefab="wendy")))["ok"])
        data = self.prompt()
        self.assertIn("薇克巴顿",data["自主生存指南"])
        self.assertIn("我的说话节奏",data["自主生存指南"])
        self.assertIn("（不说话）",data["角色玩法"]["buddy1"]["说话节奏"])
        self.assertNotIn("阿比盖尔",data["自主生存指南"])
        facts = data["建家核对"]
        self.assertEqual(facts["建设试算"]["若一起建"],dict(cookpot=1))
        table = facts["单件配方"]
        entries = [dict(zip(table["columns"], row)) for row in table["rows"]]
        book = next(r for r in entries if r["prefab"] == "book_horticulture")
        self.assertEqual(book["折算后还缺"]["cutreeds"], 2)
        self.assertEqual(facts["田间操作"]["options"][0]["id"],"pick_31")
        self.assertEqual(facts["移栽复查"]["成熟"],2)
        self.assertEqual(data["我是谁"]["随身可吃"][0]["freshness"],"stale")
        o["farm"]["options"]=[]
        o["library"]["garden"]=dict(candidates=0,settling=True)
        again = self.prompt("existing")
        self.assertEqual(again["角色玩法"]["buddy1"]["说话节奏"],data["角色玩法"]["buddy1"]["说话节奏"])
        self.assertFalse(again["建家核对"]["田间操作"]["options"])
        self.assertTrue(again["角色玩法"]["buddy1"]["园艺与恢复"]["附近催长候选"]["settling"])

    def test_wendy_ignition_handoff_uses_current_scan_even_on_resume(self):
        self.rows = {"buddy1":self.first}
        obs = self.first["observation"]
        self.actor.update(prefab="wendy",guid=99,inventory={"charcoal":2,"torch":1})
        obs.update(host_manager=True, owner=dict(self.actor), equipment=[dict(prefab="torch",usable=True)],
                   camp_work=dict(available=True, trees=[dict(status="ignitable",guid=102910),
                       dict(status="unsafe",guid=102904,unsafe_reason="near_structure"),dict(status="burnt",guid=15)]))
        obs["capabilities"] = ["ignite_tree","equip","work"]
        self.first["current_task_board"] = dict(tasks=[dict(id="pot_charcoal", status="blocked",
            blocked_reason="ignitable_tree_found",target=dict(type="inventory",prefab="charcoal",count=6))])
        self.backend.local.cfg = for_roster(load_config(BASE/"team_config.example.json"),self.rows)
        initial = self.prompt()["制炭"]["buddy1"]
        self.assertEqual(initial["可点树编号"],[102910])
        self.assertTrue(initial["有可用火把"])
        self.assertEqual(initial["找炭待重判"],["pot_charcoal"])
        self.assertIn("ignite_tree",initial["选择"])
        obs["camp_work"]["trees"][0]["status"]="unsafe"
        obs["equipment"][0]["usable"]=False
        resumed = self.prompt("existing")["制炭"]["buddy1"]
        self.assertEqual(resumed["可点树编号"],[])
        self.assertFalse(resumed["有可用火把"])

    def test_solo_wendy_sees_evidence_without_a_preset_order(self):
        self.rows={"buddy1":self.first}
        obs=self.first["observation"]
        self.actor.update(prefab="wendy",guid=99,inventory={"charcoal":1},free_slots=1)
        obs.update(host_manager=True,owner=dict(self.actor),foods=[
            dict(prefab="berries",count=2,freshness="fresh",freshness_ratio=.88),
            dict(prefab="monstermeat",count=8,freshness="stale",freshness_ratio=.33)],
            charcoal_progress=dict(ground=[dict(guid=21,can_take=False)],
                sites=[dict(guid=99,x=1,z=2,status="burnt",visible=False)]))
        self.backend.local.cfg=for_roster(load_config(BASE/"team_config.example.json"),self.rows)
        for session in (None,"resume"):
            data=self.prompt(session)
            if not session:
                self.assertIn("温蒂的营地复盘",data["自主生存指南"])
            facts=data["建家核对"]
            self.assertEqual(facts["制炭复查"]["在包"],1)
            self.assertFalse(facts["制炭复查"]["树况（visible=false仅供回访）"][0]["visible"])
            self.assertEqual(facts["随身易腐（先列余量低的堆）"][0]["prefab"],"monstermeat")
            self.assertEqual(facts["主物品栏空位"],1)
            self.assertNotIn("tasks",facts)

    def test_ready_meal_in_fresh_and_resumed_wendy_prompt(self):
        self.rows = {"buddy1": self.first}
        obs = self.first["observation"]
        self.actor.update(prefab="wendy", guid=99, inventory={})
        obs.update(host_manager=True, owner=dict(self.actor), capabilities=["cook_meal"],
                   places=dict(buildings=[dict(id="building:90", prefab="cookpot", status="observed"),
                                         dict(id="building:91", prefab="cookpot", status="remembered")]),
                   camp_work=dict(available=True, fixtures=[dict(building_id="building:90", prefab="cookpot",
                                                                 phase="ready", product="meatballs")]))
        self.backend.local.cfg = for_roster(load_config(BASE/"team_config.example.json"), self.rows)
        for session in (None, "existing"):
            pots = self.prompt(session)["锅况"]["buddy1"]
            self.assertEqual(pots[0]["可取餐"], dict(type="harvest_meal", building_id="building:90", product="meatballs"))
            self.assertNotIn("可取餐", pots[1])
        self.first["_claimed_pots"] = ["building:90"]
        self.assertNotIn("可取餐", self.prompt("existing")["锅况"]["buddy1"][0])
        self.first["_claimed_pots"] = []
        obs["camp_work"]["fixtures"][0]["phase"] = "unavailable"
        self.assertNotIn("可取餐", self.prompt("existing")["锅况"]["buddy1"][0])

    def test_solo_wendy_uses_building_guide_and_refreshes_inventory(self):
        self.rows = {"buddy1": self.first}
        obs = self.first["observation"]
        self.actor.update(prefab="wendy",guid=99,inventory={"charcoal": 5})
        obs.update(host_manager=True,owner=dict(self.actor),sister_summoned=True)
        obs["recipes"] = {"cookpot":dict(supported=True, known=False, can_prototype=False,
                                       ingredients=[dict(prefab="charcoal",count=6)])}
        self.backend.local.cfg = for_roster(load_config(BASE/"team_config.example.json"), self.rows)
        initial = self.prompt()
        self.assertIn("首锅怎么推进", initial["自主生存指南"])
        self.assertNotIn("阿吉备镐", initial["自主生存指南"])
        for cue in ("回来试钓", "补齐续煮", "三块冰"):
            self.assertIn(cue, initial["自主生存指南"])
        self.assertEqual(initial["建家核对"]["单件配方"]["cookpot"]["折算后还缺"], {"charcoal":1})
        self.actor["inventory"]["charcoal"] = 6
        resumed = self.prompt("existing")
        self.assertNotIn("自主生存指南", resumed)
        self.assertTrue(resumed["角色玩法"]["buddy1"]["姐姐状态"]["已召唤"])
        pot = resumed["建家核对"]["单件配方"]["cookpot"]
        self.assertEqual(pot["折算后还缺"], {})
        self.assertFalse(pot["can_prototype"])

    def test_wendy_estimates_are_not_commands_and_refresh_on_resume(self):
        self.rows = {"buddy1": self.first}
        obs = self.first["observation"]
        self.actor.update(prefab="wendy",guid=99,inventory=dict(froglegs=8,twigs=6,rocks=7,cutstone=1,charcoal=6))
        obs.update(host_manager=True,owner=dict(self.actor),sister_summoned=True,sister_health=220,
                   sister_health_max=300,sister_distance=5,sister_combat_hits=8,places=dict(buildings=[]),
                   structures=[],capabilities=["cook_meal"],farm=dict(nursery=dict(full=True,
                   ready={"berrybush":1},history=dict(picked={"berrybush":1},received={"berries":1}))))
        def recipe(**items):
            return dict(supported=True, ingredients=[dict(prefab=k,count=v) for k,v in items.items()])
        obs["recipes"] = dict(researchlab=recipe(rocks=4),cookpot=recipe(cutstone=3,charcoal=6,twigs=6),
                              cutstone=recipe(rocks=3),torch=recipe(twigs=2,cutgrass=2))
        obs["camp_work"] = dict(available=True,meals=[
            dict(product="meatballs",ingredients=["berries"]*3+["froglegs"]),
            dict(product="frogglebunwich",ingredients=["twigs","twigs","carrot","froglegs"]),
            dict(product="meatballs",ingredients=["carrot"]*3+["froglegs"])])
        self.backend.local.cfg = for_roster(load_config(BASE/"team_config.example.json"),self.rows)
        data=self.prompt()
        self.assertIn("备餐估算",data["自主生存指南"])
        self.assertIn("首锅怎么推进",data["自主生存指南"])
        self.assertEqual(data["角色玩法"]["buddy1"]["姐姐状态"]["生命"],220)
        facts=data["建家核对"]
        self.assertEqual(facts["建设试算"]["合计还缺"],dict(rocks=3))
        self.assertEqual(facts["建设试算"]["若另备一支火把总缺口"],dict(rocks=3,twigs=2,cutgrass=2))
        self.assertNotIn("眼前空锅备选",facts)
        key="备餐估算（扣除试算用料，任选其一）"
        gaps={item["菜品"]:item["还缺"] for item in facts[key]}
        self.assertEqual(gaps,dict(meatballs={"berries":3},frogglebunwich={"twigs":2,"carrot":1}))
        self.assertEqual(facts["移栽复查"]["成熟"],{"berrybush":1})
        obs["farm"]["nursery"]["full"]=False
        obs.update(sister_health=80,sister_reason="sister_hurt",sister_ready=False)
        self.actor["inventory"]["berries"]=3
        obs["places"]["buildings"]=[dict(prefab="researchlab",id="building:15",status="unconfirmed")]
        data=self.prompt("existing")
        info=data["角色玩法"]["buddy1"]["姐姐状态"]
        self.assertEqual((info["生命"],info["自动协猎未就绪原因"]),(80,"sister_hurt"))
        facts=data["建家核对"]
        self.assertNotIn("成熟",facts["移栽复查"])
        self.assertEqual(facts["建设试算"]["合计还缺"],{})
        self.assertEqual(facts[key][0]["还缺"],{})
        self.assertNotIn("眼前空锅备选",facts)

    def test_queued_buildings_share_bricks_and_buffered_work_costs_once(self):
        from team_capabilities.planning.solo_build import camp_facts
        def recipe(**items):
            return dict(supported=True, ingredients=[dict(prefab=k,count=v) for k,v in items.items()])
        def build(key, status):
            return dict(status=status,target=dict(type="structure",prefab=key))
        obs = dict(buddy=dict(prefab="wendy",inventory=dict(cutstone=3,rocks=2)),
                   places=dict(buildings=[dict(prefab="researchlab",status="observed")]),
                   recipes=dict(cutstone=recipe(rocks=3),cookpot=recipe(cutstone=3),
                                icebox=recipe(cutstone=1),tent=recipe(silk=6)))
        tasks=[build("cookpot","blocked"),build("icebox","ready"),build("tent","cancelled")]
        row=dict(observation=obs,current_task_board=dict(tasks=tasks))
        before=json.dumps(row)
        facts=camp_facts(row)
        self.assertEqual(json.dumps(row),before)
        self.assertEqual(facts["建设试算"]["其中已排队"],dict(cookpot=1,icebox=1))
        self.assertEqual(facts["建设试算"]["合计还缺"],{"rocks":1})
        obs["recipes"]["cookpot"]["buffered"]=True
        self.assertEqual(camp_facts(row)["建设试算"]["合计还缺"],{})
        tasks.append(build("cookpot","ready"))
        self.assertEqual(camp_facts(row)["建设试算"]["合计还缺"],{"rocks":1})

    def test_actual_character_and_live_clues_survive_compaction(self):
        initial = self.prompt()
        self.assertIn("队伍独立决策",initial["自主生存指南"])
        self.first["observation"]["equipment"] = [dict(prefab="spear_wathgrithr",usable=True)]
        self.first["observation"]["foods"] = [dict(prefab="cookedmeat",count=1,hunger_delta=25)]
        self.actor["inventory"] = dict(cookedmeat=1,carrot=3)
        resumed = self.prompt("existing")
        self.assertEqual(resumed["我是谁"]["随身可吃"],self.first["observation"]["foods"])
        self.assertNotIn("自主生存指南",resumed)
        self.assertEqual(resumed["角色玩法"]["buddy1"]["可用装备"],["spear_wathgrithr"])
        for data, meat_count in ((initial,0),(resumed,1)):
            profiles = data["角色玩法"]
            self.assertEqual(data["我是谁"]["控制对象"],"buddy1")
            self.assertEqual(data["我是谁"]["称呼"],"肥鱼")
            self.assertIn("女武神",data["我是谁"]["角色"])
            self.assertEqual(profiles["buddy1"]["当前角色"],"wathgrithr")
            self.assertIn("女武神",profiles["buddy1"]["玩法"])
            self.assertIn("姐姐状态",profiles["buddy4"])
            self.assertIn("睡觉",profiles["buddy2"]["玩法"])
            self.assertIn("工程",profiles["buddy3"]["玩法"])
            goal = data["目标进度"]["buddy1"]["大肉"]
            self.assertEqual([p["x"] for p in goal["未核实岩地"]],[218])
            self.assertEqual(goal["大肉在包"],meat_count)

    def test_rebinding_discards_previous_role_and_search_state(self):
        self.actor["position"] = dict(x=218,z=2)
        self.assertEqual(self.prompt()["目标进度"]["buddy1"]["大肉"]["已查或受阻"],1)
        self.actor.update(prefab="wilson",position=dict(x=0,z=2))
        changed = self.prompt("existing")
        self.assertIn("自主生存指南",changed)
        self.assertEqual(changed["我是谁"]["当前角色"],"wilson")
        self.assertNotIn("大肉",changed["目标进度"]["buddy1"])
        self.assertNotIn("女武神",changed["角色玩法"]["buddy1"]["玩法"])
        self.actor["prefab"] = "wathgrithr"
        self.assertEqual(self.prompt("existing")["目标进度"]["buddy1"]["大肉"]["已查或受阻"],0)
