"""Single-player bell orders, cold-weather alternatives and observed loot."""
import unittest
from pathlib import Path

from executor.board_contract import expand_assignment, team_plan_json_schema, validate_plan
from executor.companion_tasks import CompanionTasks, validate_target
from executor.team_runner import nearby_loot
from executor.world_graph import WorldGraph
from team_capabilities.planning.solo_build import camp_facts, solo_guide
from . import test_solo_quarry


class BellOrders(unittest.TestCase):
    def setUp(self):
        f = test_solo_quarry.SoloQuarry()
        f.setUp()
        self.o, self.row = f.o, f.row
        self.cow = dict(guid=17, can_bind=True, can_release=False, can_attack=False, isolated=False)
        self.o.update(capabilities=["move","collect","combat","beefalo_bell","craft"],
                      beefalo_hunt=dict(animals=[self.cow], bell_guid=3, radius=40),
                      enemies=[dict(guid=17, prefab="beefalo", distance=5)])
        self.o["buddy"].update(health=140,health_max=150,hunger=60,free_slots=3)

    def plan(self, **kwargs):
        c = CompanionTasks()
        raw = dict(goal="备牛角帽", tasks=[dict(id="pull", priority=1, **kwargs)])
        c.adopt(validate_plan(expand_assignment(raw,self.row),self.row),self.o)
        return c

    def test_explicit_bell_order_and_target_specific_receipt(self):
        schema = team_plan_json_schema()
        self.assertIn("beefalo_bell",str(schema))
        self.assertIn("bell_action",str(schema))
        for mode,reason in (("bind","beefalo_bound"),("release","beefalo_released")):
            self.cow.update(can_bind=mode=="bind",can_release=mode=="release")
            c = self.plan(type="beefalo_bell", target_guid=17, bell_action=mode)
            t,op,args = c.next_action(self.o)
            self.assertEqual((op,args),("beefalo_bell",dict(target_guid=17,bell_action=mode)))
            c.note_action(t,op,args)
            receipt=dict(status="completed",reason=reason,data=dict(target_guid=18))
            self.assertFalse(c.on_result(t["id"],receipt,self.o))
            self.assertFalse(c.goals.records["pull"].get("nextgen_done"))
            receipt["data"]["target_guid"]=17
            self.assertTrue(c.on_result(t["id"],receipt,self.o))
            self.assertTrue(c.goals.records["pull"]["nextgen_done"])

    def test_reject_missing_stale_and_other_players_bell(self):
        for guid,mode in [(True,"bind"),(17,"kill"),(-1,"bind")]:
            with self.assertRaises(ValueError):
                validate_target(dict(type="beefalo_bell",target_guid=guid,bell_action=mode))
        c = self.plan(type="beefalo_bell",target_guid=17,bell_action="bind")
        self.o["beefalo_hunt"]["other_bond"]=True
        self.assertEqual(c.next_action(self.o)[1],"needs_replan")
        self.o["beefalo_hunt"].update(other_bond=False,animals=[])
        self.assertEqual(c.next_action(self.o)[1],"needs_replan")
        self.o["capabilities"].remove("beefalo_bell")
        self.assertRaises(ValueError,self.plan,type="beefalo_bell",target_guid=17,bell_action="bind")

    def test_attack_requires_current_exact_isolation(self):
        c = self.plan(type="attack",target_guid=17)
        self.assertEqual(c.next_action(self.o)[1],"needs_replan")
        self.cow.update(isolated=True,can_attack=True)
        self.assertEqual(c.next_action(self.o)[1],"attack")
        wildcard=self.plan(type="attack",prefab="beefalo")
        self.assertEqual(wildcard.next_action(self.o)[1],"needs_replan")
        self.cow.update(guid=18)
        self.assertEqual(c.next_action(self.o)[1],"needs_replan")

    def test_clue_not_a_target_and_loot_not_inventory(self):
        g=WorldGraph()
        g.observe(dict(world=dict(day=7,world_id="bell"),perception=dict(cell_size=4,
            pois=[dict(prefab="beefalo",x=79,z=39,guid=111)])))
        notes=g.summary(None)["field_notes"]
        self.assertEqual(notes[0],dict(prefab="beefalo",x=79,z=39,seen_day=7))
        self.o.update(world=dict(phase="day"),nearby=[
            dict(product=p,kind="pickup",guid=i,can_take=True,distance=i) for i,p in
            [(1,"meat"),(2,"beefalowool"),(3,"horn")]])
        self.assertEqual(nearby_loot(self.o,None),3)
        self.o["_team_claimed_products"]=["horn"]
        self.assertEqual(nearby_loot(self.o,None),2)
        self.o["recipes"]={"beefalohat":dict(supported=True,ingredients=[
            dict(prefab="beefalowool",count=8),dict(prefab="horn",count=1)])}
        self.o["buddy"]["inventory"]=dict(beef_bell=1,beefalowool=6)
        def budget():
            return camp_facts(self.row)["出门核对"]["各方案按随身单独试算"]["牛铃和牛角帽"]
        self.assertEqual(budget()["还缺"],dict(beefalowool=2,horn=1))
        self.o["buddy"]["inventory"]=dict(beefalohat=1)
        self.assertTrue(budget()["已备牛角帽"])
        self.assertIn("beefalo_bell",solo_guide(Path(".agents/skills/play-dst"),"wendy"))
