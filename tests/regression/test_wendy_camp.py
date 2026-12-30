"""Offline evidence for the managed single-player Wendy. No live game writes."""
from unittest import TestCase
from common.camp_work import pending_food
from executor.team_runner import field_meal, pickup_view
from team_capabilities.execution.buddy_action_validator import validate_action
from team_capabilities.planning.solo_build import camp_facts
from team_capabilities.runtime.buddy_config import DEFAULT_CONFIG, for_roster, restricted_actions_for


class WendyCamp(TestCase):
    def setUp(self):
        self.b = dict(guid=45, prefab="wendy", free_slots=2, hunger=60, hunger_max=150,
                      inventory=dict(froglegs=1, berries=3))
        self.pot = dict(building_id="building:44", prefab="cookpot", contents_known=True,
                        phase="closed", items=[])
        self.o = dict(host_manager=True, buddy=self.b, owner=dict(guid=45),
                      capabilities=["eat"], world=dict(phase="day"), bound=True,
                      foods=[dict(prefab="froglegs",count=1,hunger_delta=12.5,
                                  sanity_delta=-10,health_delta=0,freshness="fresh")],
                      refueling=dict(targets=[dict(lit=True,prefab="firepit",distance=2)]),
                      camp_work=dict(available=True,fixtures=[self.pot]))
        self.task = dict(status="blocked",target=dict(type="cook_meal",building_id="building:44",
                         product="meatballs",ingredients=["berries"]*3+["froglegs"]))
        self.row = dict(observation=self.o,current_task_board=dict(tasks=[self.task]))

    def auto(self):
        return field_meal(self.o,[self.task],100,None,0)

    def test_planting_reserve_and_fire_meal(self):
        from team_capabilities.camp.buddy_camp import seed_allowed
        self.b.update(prefab="wickerbottom",hunger=21,inventory=dict(farm_plow_item=1,seeds=5,acorn=4))
        self.o.update(foods=[dict(prefab="seeds",count=5,hunger_delta=4.68,health_delta=0,sanity_delta=0)])
        def snack():
            return field_meal(self.o,[],100,None,0,has_teammates=True)
        self.assertFalse(seed_allowed(self.o))
        self.assertIsNone(snack())
        self.o["can_roast_acorn"]=True
        self.assertEqual(snack()[1]["prefab"],"acorn")
        self.assertTrue(snack()[1]["roast_nearby"])
        self.o["refueling"]["targets"][0]["lit"]=False
        self.assertIsNone(snack())
        self.b["hunger"]=12
        self.assertTrue(seed_allowed(self.o))
        self.assertEqual(snack()[1]["prefab"],"seeds")
        self.b["hunger"]=21
        self.b["inventory"].pop("farm_plow_item")
        self.assertEqual(snack()[1]["prefab"],"seeds")
        self.o.update(farm=dict(verified=dict(last_seen_fields=1)))
        self.o["capabilities"].append("farm_plot")
        self.assertIsNone(snack())

    def test_duo_host_keeps_meat_for_team_except_in_emergency(self):
        self.assertEqual(field_meal(self.o, [], 100, None, 0)[1]["prefab"], "froglegs")
        self.assertIsNone(field_meal(self.o, [], 100, None, 0, has_teammates=True))
        self.b["hunger"] = 12
        self.assertEqual(field_meal(self.o, [], 100, None, 0,
                                    has_teammates=True)[1]["prefab"], "froglegs")

    def test_emergency_ice_after_roast_and_only_with_real_space(self):
        self.b.update(hunger=8, free_slots=0, pack_free_slots=1,
                      inventory=dict(ice=3, froglegs=3, **{"item%d"%n:1 for n in range(13)}))
        self.o["foods"].append(dict(prefab="ice",count=3,hunger_delta=2.34,
                                    sanity_delta=0,health_delta=0,freshness="fresh"))
        def source():
            return field_meal(self.o,[],100,None,0,has_teammates=True)[1]["prefab"]
        self.assertEqual(source(),"froglegs")
        self.b["pack_free_slots"]=0
        self.assertEqual(source(),"ice")
        self.b["pack_free_slots"]=1
        self.o["refueling"]["targets"][0]["lit"]=False
        self.assertEqual(source(),"ice")

    def test_trail_and_camp_keep_fillers_until_emergency(self):
        from executor.team_runner import trail_stop
        self.b.update(hunger=25,inventory=dict(ice=2,berries=1,monstermeat=1))
        self.o["foods"]=[dict(prefab=p,count=1,hunger_delta=5,sanity_delta=0,health_delta=0)
                         for p in ("ice","berries")]
        self.assertIsNone(trail_stop(self.o,None,[],ores=()))
        self.assertIsNone(field_meal(self.o,[],100,None,0))
        self.b["inventory"]["berries"]=2
        self.assertEqual(trail_stop(self.o,None,[],ores=()),("eat","berries"))
        self.b.update(hunger=0,inventory=dict(ice=2,berries=1,monstermeat=1))
        self.assertEqual(trail_stop(self.o,None,[],ores=())[0],"eat")

    def test_pending_pot_uses_real_slots_and_counts(self):
        self.assertIsNone(self.auto())
        self.b["inventory"]["froglegs"]=2
        self.assertEqual(self.auto()[1]["prefab"],"froglegs")
        self.b["inventory"]["froglegs"]=1
        self.pot["items"]=[dict(prefab="froglegs",count=1),dict(prefab="berries",count=2)]
        self.assertEqual(pending_food(self.o,[self.task]),dict(berries=1))
        self.assertEqual(camp_facts(self.row)["当前锅况"][0]["已装"],dict(froglegs=1,berries=2))
        self.assertEqual(self.auto()[1]["prefab"],"froglegs")
        self.pot["contents_known"]=False
        self.assertIsNone(self.auto())
        self.task["meal_started"]=True
        self.assertTrue(self.auto())
        self.task.update(meal_started=False,status="cancelled")
        self.assertTrue(self.auto())

    def test_life_saving_food_and_last_slot(self):
        self.b.update(hunger=0)
        self.assertEqual(self.auto()[1]["prefab"],"froglegs")
        self.b["inventory"]["meatballs"]=1
        self.o["foods"].append(dict(prefab="meatballs",count=1,hunger_delta=62.5,health_delta=3,sanity_delta=5))
        self.assertEqual(self.auto()[1]["prefab"],"meatballs")
        self.o["nearby"]=[dict(kind="pickup",guid=19,product="silk")]
        self.b["free_slots"]=1
        self.assertTrue(pickup_view(self.o,[])["nearby"])
        self.pot["phase"]="ready"
        self.assertFalse(pickup_view(self.o,[])["nearby"])
        self.assertTrue(self.o["nearby"])
        self.b.update(free_slots=0,pack_free_slots=1)
        self.assertFalse(pickup_view(self.o,[])["nearby"])
        self.b["pack_free_slots"]=2
        self.assertTrue(pickup_view(self.o,[])["nearby"])

    def test_farm_and_chest_scope_and_custom_denial(self):
        self.o.update(capabilities=["farm_plot","storage"],
                      farm=dict(solo_storage=True,options=[dict(id="pick_77",action="farm_pick")],
                                supplies_bins=[9],solo_bin_count=1),
                      containers=[dict(guid=9,free_slots=4),dict(guid=10,free_slots=3)])
        members = {"buddy1":self.row}
        cfg=for_roster(DEFAULT_CONFIG,members)
        self.assertTrue({"farm_plot","deposit","withdraw","attack"}.isdisjoint(restricted_actions_for("buddy1",cfg)))
        def valid(pid):
            return validate_action(dict(type="farm_plot",plot_id=pid),slot="buddy1",obs=self.o)["ok"]
        self.assertTrue(valid("pick_77"))
        self.assertFalse(valid("pick_78"))
        facts=camp_facts(self.row)
        self.assertEqual(facts["田间操作"]["options"][0]["id"],"pick_77")
        self.assertEqual([c["guid"] for c in facts["自己建的箱子"]["附近可见"]],[9])
        custom=dict(DEFAULT_CONFIG,buddies={"buddy1":dict(restricted_actions=["farm_plot","withdraw"])})
        self.assertEqual(restricted_actions_for("buddy1",for_roster(custom,members)),{"farm_plot","withdraw"})
        self.o["owner"]["guid"]=46
        self.assertFalse(valid("pick_77"))
