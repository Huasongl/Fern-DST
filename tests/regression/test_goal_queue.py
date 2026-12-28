"""Real camp arbitration with the same crew across pauses, interrupts and replays."""
from unittest import TestCase

from team_capabilities.camp.goal_queue import GoalQueue
from team_capabilities.camp.buddy_production_shift import Shift
from team_capabilities.execution.buddy_autonomy import needs_review, owner
from . import test_squad_night_charcoal as squad
from .test_squad4_handoff_and_evening import make_squad4, sync_household


class Goals(TestCase):
    def setUp(self):
        self.rows = make_squad4()
        for i, r in enumerate(self.rows.values(),1):
            o = r["observation"]
            o.update(structures=[], places={}, recipes={})
            o["buddy"].update(guid=i, inventory={})
        self.host = self.rows["buddy2"]
        self.o = self.host["observation"]
        self.queue = GoalQueue()
        self.shift = Shift()
        self.observe()

    def observe(self):
        sync_household(self.rows)
        self.queue.begin(self.o["world"]["world_id"], self.rows)
        self.queue.observe(self.rows, self.shift)

    def test_only_observed_placement_finishes_and_loss_reopens(self):
        self.queue.accepted("buddy2",dict(id="pot",target=dict(type="structure",prefab="cookpot")))
        self.host["current_task_board"]["tasks"] = [
            dict(id="pot",status="done",target=dict(type="structure",prefab="cookpot"))]
        self.o["recipes"]["cookpot"]=dict(supported=True,buffered=True)
        self.observe()
        self.assertEqual(self.queue.pending["cookpot"].stage,"待放置")
        site=dict(prefab="cookpot",guid=82,x=2,z=1,status="unconfirmed")
        self.o["structures"]=[site]
        self.observe()
        self.assertEqual(self.queue.pending["cookpot"].stage,"待核实建筑")
        site.update(status="observed")
        self.observe()
        self.assertNotIn("cookpot",self.queue.pending)
        self.o["structures"]=[]
        self.observe()
        self.assertNotIn("cookpot",self.queue.pending)
        self.o["structures"]=[dict(site,status="missing")]
        self.observe()
        self.assertIn("cookpot",self.queue.pending)

    def test_pause_does_not_credit_fire_or_reserve_a_role_forever(self):
        step = dict(id="burn",target=dict(type="ignite_tree",tree_guid=45))
        self.queue.accepted("buddy2",step)
        self.host["current_task_board"]["tasks"]=[dict(step,status="interrupted")]
        self.observe()
        goal=self.queue.pending["cookpot"]
        self.assertFalse(goal.owner)
        self.assertIn("buddy2",self.queue.review)
        self.assertEqual(goal.missing["charcoal"],6)
        self.o["buddy"]["inventory"]=dict(charcoal=3,cutstone=2,rocks=1)
        self.observe()
        self.assertEqual(goal.missing, dict(charcoal=3,twigs=6,rocks=2))
        self.o["buddy"]["inventory"]["charcoal"]=6
        self.observe()
        self.assertNotIn("charcoal",goal.missing)
        self.assertIn("cookpot",self.queue.pending)

    def test_ai_exploration_cannot_be_taken_over_by_a_build(self):
        self.queue.accepted("buddy2",dict(id="burn",target=dict(type="ignite_tree")))
        self.observe()
        self.assertEqual(self.shift.pot_lead, "buddy2")
        self.host["current_task_board"]["tasks"]=[dict(id="mine",status="ready",
                                                      target=dict(type="explore",stop_on_products=["goldnugget"]))]
        self.observe()
        self.assertIsNone(self.shift.pot_lead)
        self.assertFalse(self.queue.pending["cookpot"].owner)
        self.assertEqual(self.host["_goal_queue"]["探索中"],["buddy2"])
        self.assertEqual(owner(self.host),"executor")
        self.assertFalse(needs_review(self.host,None,100,queued=True))
        self.host["current_task_board"]["tasks"][0]["status"]="interrupted"
        self.observe()
        self.assertNotIn("buddy2",self.host["_goal_queue"]["探索中"])
        self.assertEqual(self.host["_goal_queue"]["本人中断的探索物资"], ["goldnugget"])
        self.assertIn("buddy2",self.queue.review)
        self.assertTrue(needs_review(self.host,None,100,queued=True))
        self.queue.reviewed("buddy2")
        self.observe()
        self.assertNotIn("buddy2",self.queue.review)

    def test_same_day_rollback_and_world_change_drop_assignments(self):
        self.queue.accepted("buddy2",dict(id="burn",target=dict(type="ignite_tree")))
        self.o["world"]["seconds_until_next_phase"]+=80
        self.observe()
        self.assertFalse(self.queue.pending["cookpot"].owner)
        self.queue.begin("another",self.rows)
        self.assertFalse(self.queue.pending)

    def test_model_turn_after_short_steps_never_interrupts_running_action(self):
        for i in range(3):
            self.queue.accepted("buddy2",dict(id=str(i),target=dict(type="inventory",prefab="charcoal")))
        self.observe()
        self.assertIn("buddy2",self.queue.review)
        self.host["active_task_id"]="2"
        self.assertFalse(needs_review(self.host,None,100,queued=True))
        self.host["active_task_id"]=None
        self.assertTrue(needs_review(self.host,None,100,queued=True))


class Daylight(TestCase):
    def setUp(self):
        self.run4 = squad.NightCharcoal()
        self.run4.setUp()
        for row in self.run4.rows.values():
            o = row["observation"]
            o["world"].update(day=1, phase="day", seconds_until_next_phase=170)
            o["buddy"].update(hunger=112, inventory=dict(torch=1,axe=1))
        self.row = self.run4.rows["buddy2"]
        self.o = self.row["observation"]
        self.o["buddy"]["inventory"]["cutstone"]=2
        self.assertEqual(self.run4.fires(100), {"buddy2":102})
        self.assertEqual(self.run4.accept("buddy2",100)[0],"ignite_tree")
        self.tree = self.o["camp_work"]["trees"][0]
        self.tree["status"]="burning"

    def test_retreat_then_swap_before_idle_chores(self):
        self.o["perception"]["points"]=[dict(x=114,z=0,reachable=True)]
        self.assertEqual(self.run4.plan(101)["buddy2"]["type"],"move_to")
        self.o["buddy"]["position"]["x"]=114
        self.assertEqual(self.run4.plan(104)["buddy2"],dict(type="equip",prefab="axe"))
        self.assertEqual(self.run4.accept("buddy2",104)[0],"equip")
        self.o["equipment"][0]["equipped"]=False
        self.o["equipment"][1]["equipped"]=True
        self.tree.update(status="burnt",distance=12)
        self.o["work_targets"]=[dict(self.tree,work="CHOP",products=["charcoal"],remaining=1)]
        self.assertEqual(self.run4.plan(130)["buddy2"]["prefab"],"charcoal")

    def test_same_day_revisit_once_and_yield_to_ai_and_danger(self):
        self.run4.plan(101)
        self.o["camp_work"]["trees"]=[]
        self.o["equipment"][0]["equipped"]=False
        self.o["equipment"][1]["equipped"]=True
        self.o["buddy"]["position"]["x"]=97
        self.o["world"]["seconds_until_next_phase"]=110
        self.row["current_task_board"]["tasks"]=[dict(id="mine",status="ready",target=dict(type="explore"))]
        self.assertNotIn("buddy2",self.run4.plan(161))
        self.row["current_task_board"]["tasks"]=[]
        self.o["escape"]=True
        self.assertNotEqual(self.run4.plan(162).get("buddy2",{}).get("x"),120)
        self.o["escape"]=False
        self.assertEqual(self.run4.plan(163)["buddy2"]["x"],120)
        self.run4.accept("buddy2",163)
        self.assertNotEqual(self.run4.plan(164).get("buddy2",{}).get("x"),120)

    def test_no_stow_at_night(self):
        self.o["world"].update(phase="night",seconds_until_next_phase=40)
        self.assertNotIn(self.run4.plan(120).get("buddy2",{}).get("type"),("equip","unequip"))

    def test_daylight_stow_without_axe_and_no_resubmit_after_observation(self):
        self.o["equipment"]=self.o["equipment"][:1]
        self.o["equipment"][0]["can_unequip"]=True
        self.o["buddy"].update(free_slots=2, position=dict(x=114,z=0),inventory=dict(torch=1))
        self.o["capabilities"].append("unequip")
        self.assertEqual(self.run4.plan(104)["buddy2"],dict(type="unequip",prefab="torch"))
        self.assertEqual(self.run4.accept("buddy2",104)[0],"unequip")
        self.o["equipment"][0]["equipped"]=False
        self.run4.plan(105)
        self.assertFalse(self.run4.camp.projects.shift.overnight[102]["stow_pending"])
        self.o["equipment"][0]["equipped"]=True
        self.assertNotEqual(self.run4.plan(106).get("buddy2",{}).get("type"),"unequip")
