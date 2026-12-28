"""Offline simulation of one opening with shared inventory and native task validation."""
import unittest

from team_capabilities.perception.buddy_household import Household
from team_capabilities.camp.buddy_science_start import ScienceStart
from executor.board_contract import validate_plan
from executor.companion_tasks import CompanionTasks
from .test_production_rules import recipe
from .test_squad4_handoff_and_evening import make_squad4


class ScienceTests(unittest.TestCase):
    def setUp(self):
        self.rows = make_squad4()
        self.logic = ScienceStart()
        self.house = Household()
        self.obs = {k:r["observation"] for k,r in self.rows.items()}
        self.obs["buddy2"]["buddy"]["prefab"] = "wilson"
        self.bags = {}
        self.wood = recipe("axe", dict(twigs=1,flint=1),ready=True)
        self.lab = recipe("researchlab",dict(log=4,rocks=4,goldnugget=1),placement=True)
        for i,(k,o) in enumerate(self.obs.items()):
            o["buddy"].update(guid=100+i)
            o["world"].update(day=4)
            o["capabilities"] += ["equip","work","place"]
            o["recipes"]["researchlab"] = self.lab
            self.bags[k] = o["buddy"]["inventory"]
            self.bags[k]["torch"] = 1
        self.miner, self.manager, self.logger, self.guard = self.bags.values()

    def order(self, time=1, deny=None, busy=()):
        hh = self.house.update(self.rows, time)
        for row in self.rows.values():
            row["household"] = hh
        orders = self.logic.orders(self.rows,time,deny or {},busy)
        for k,target in orders.items():
            self.board(k,target)
        return orders

    def board(self,k,target):
        return validate_plan(dict(goal="自主生存",tasks=[dict(
            id="first",title="建设一本",target=target,priority=1,focus=True,
            search_budget_seconds=60,search_budget_distance=180)]),self.rows[k])

    def native(self,k,target):
        runner = CompanionTasks()
        runner.adopt(self.board(k,target),self.obs[k])
        return runner.next_action(self.obs[k])[1]

    def pos(self,k,x,z=0):
        self.obs[k]["buddy"]["position"] = dict(x=x,z=z)

    def test_miner_can_use_local_wood_while_remote_logs_in_transit(self):
        self.pos("buddy2",85)
        self.pos("buddy3",1)
        self.manager.update(log=20)
        self.logger.update(goldnugget=4,rocks=12,twigs=7,flint=6)
        self.obs["buddy3"]["recipes"]["axe"]=self.wood
        self.obs["buddy3"]["work_targets"]=[dict(work="CHOP",products=["log"],guid=10,x=4,z=0)]
        self.assertEqual(self.order()["buddy3"]["recipe_id"],"axe")
        self.obs["buddy3"]["equipment"]=[dict(usable=True,guid=34,prefab="axe",tools=["CHOP"])]
        action=self.order(2)["buddy3"]
        self.assertEqual(action["prefab"],"log")
        self.assertFalse(action["allow_search"])
        self.pos("buddy2",2)
        self.assertNotEqual(self.order(3).get("buddy3",{}).get("prefab"),"log")

    def test_day_four_live_shortage_then_native_chop_transfer_and_place(self):
        self.miner.update(twigs=40,cutgrass=40,flint=13,rocks=15,goldnugget=3,froglegs=3)
        self.manager.update(twigs=40,cutgrass=40,carrot=5,berries=3)
        self.logger.update(twigs=39,cutgrass=36,flint=1)
        self.pos("buddy1",-130,11)
        self.pos("buddy2",-206,30)
        self.pos("buddy3",-6,242)
        for k in ("buddy1","buddy3"):
            self.obs[k]["recipes"]["axe"] = self.wood
        out = self.order()
        self.assertEqual(out["buddy1"]["type"],"move_to")
        self.assertEqual(out["buddy2"]["type"],"move_to")
        self.assertEqual(out["buddy3"],dict(type="inventory",prefab="axe",recipe_id="axe",count=1))
        self.assertEqual(self.native("buddy3",out["buddy3"]),"craft")
        self.assertNotIn("buddy4",out)
        self.logger.update(axe=1,flint=0,twigs=38)
        o = self.obs["buddy3"]
        o["equipment"] = [dict(guid=999,prefab="axe",tools=["CHOP"],usable=True,equipped=True)]
        o["work_targets"] = [dict(guid=456,prefab="evergreen",products=["log"],work="CHOP",distance=3)]
        out = self.order(5)
        self.assertEqual(out["buddy3"]["count"],6)
        self.assertEqual(self.native("buddy3",out["buddy3"]),"work")
        self.logger.update(log=3)
        self.assertEqual(self.order(9)["buddy3"]["count"],6)
        self.logger.update(log=6)
        self.assertEqual(self.order(13)["buddy3"]["type"],"move_to")
        for i,k in enumerate(self.rows):
            self.pos(k,i)
        for t in (16,19):
            offers = self.order(t)
            hand = [(k,v) for k,v in offers.items() if v["type"] == "give_buddy"]
            self.assertEqual(len(hand),1)
            k,g = hand[0]
            self.assertEqual(self.native(k,g),"give_buddy")
            p,n = g["prefab"],g["count"]
            self.bags[k][p] -= n
            self.bags[g["target_buddy_id"]][p] = n
        self.lab["ready"] = True
        built = self.order(23)
        self.assertEqual(list(built),["buddy3"])
        self.assertEqual(built["buddy3"]["prefab"],"researchlab")
        self.assertEqual(self.native("buddy3",built["buddy3"]),"place")
        self.obs["buddy1"]["places"]["buildings"] = [dict(prefab="researchlab",status="observed",x=3,z=2)]
        self.assertEqual(self.order(25),{})

    def test_guard_can_decline_then_accept_the_same_offer(self):
        for row in self.rows.values():
            row["_independent_cook"]=True
        self.guard.update(rocks=9,log=6,goldnugget=2,smallmeat=1)
        self.lab.update(ready=True)
        self.assertNotIn("buddy4",self.order())
        self.assertIn("buddy4",self.logic.declined)
        self.assertNotEqual(self.logic.builder,"buddy4")
        self.assertNotEqual(self.logic.waiting,"buddy4")
        self.guard.update(spear_wathgrithr=1,wathgrithrhat=1)
        self.assertEqual(self.order(2)["buddy4"]["prefab"],"researchlab")
        self.assertFalse(self.logic.declined)

    def test_reserves_not_double_counted(self):
        self.manager.update(log=4,goldnugget=1,rocks=4)
        self.miner.update(log=4)
        self.lab["ready"] = True
        self.assertEqual(self.order(),{"buddy1":dict(type="give_buddy",prefab="log",count=2,
                                                   target_buddy_id="buddy2")})
        self.manager.update(log=6)
        self.miner.update(log=2)
        self.assertEqual(self.order(3)["buddy2"]["type"],"structure")

    def test_real_recipe_cost_and_camp_restriction(self):
        self.manager.update(log=5,goldnugget=1,rocks=4)
        self.lab["ready"] = True
        self.assertFalse(self.order())
        self.lab["ingredients"][0]["count"] = 3
        blocked = self.order(2,{"buddy2":{"structure"}})
        self.assertNotEqual(blocked.get("buddy2",{}).get("type"),"structure")
        self.assertEqual(self.order(3)["buddy2"]["type"],"structure")
        self.pos("buddy2",111)
        self.assertEqual(self.order(4)["buddy2"]["type"],"move_to")

    def test_no_remote_give_and_no_duplicate_on_busy(self):
        self.miner.update(goldnugget=1,rocks=4)
        self.manager.update(log=6)
        self.pos("buddy1",6)
        self.assertEqual(self.order()["buddy1"]["type"],"move_to")
        self.pos("buddy1",2)
        self.assertFalse(self.order(2,busy={"buddy2"}))
        self.assertFalse(self.order(3,{"buddy1":{"give_buddy"}}))
        self.assertEqual(self.order(4)["buddy1"]["target_buddy_id"],"buddy2")
        self.rows["buddy1"]["current_task_board"]["tasks"] = [
            dict(id="g",status="ready",target=self.order(5)["buddy1"])]
        self.assertEqual(self.order(6),{})

    def test_no_duplicate_build_during_action_or_unconfirmed(self):
        self.miner.update(log=6,rocks=4,goldnugget=1)
        self.lab["ready"] = True
        self.obs["buddy3"]["places"]["buildings"] = [dict(prefab="researchlab2",status="unconfirmed")]
        self.assertFalse(self.order())
        self.obs["buddy3"]["places"]["buildings"] = []
        task = dict(id="build",target=dict(type="structure",prefab="researchlab"))
        for status in ["ready","done","in_progress"]:
            self.rows["buddy3"]["current_task_board"]["tasks"] = [dict(task,status=status)]
            self.assertFalse(self.order(10))

    def test_dusk_and_day_four_manager_stays_local(self):
        self.manager.update(twigs=6,flint=1)
        o = self.obs["buddy2"]
        o["recipes"]["axe"] = self.wood
        self.assertFalse(self.order())
        o["work_targets"] = [dict(work="CHOP",products=["log"],guid=51,x=5,z=0)]
        self.assertEqual(self.order(2)["buddy2"]["prefab"],"axe")
        o["world"].update(phase="dusk",seconds_until_next_phase=20)
        self.assertFalse(self.order(3))

    def test_single_logger_honors_interruptions_and_reassigns_after_death(self):
        for k in ("buddy1","buddy3"):
            self.bags[k].update(twigs=10,flint=2)
            self.obs[k]["recipes"]["axe"] = self.wood
        self.assertEqual(list(self.order()),["buddy3"])
        self.assertFalse(self.order(2,busy={"buddy3"}))
        self.obs["buddy3"]["buddy"]["dead"] = True
        self.assertEqual(list(self.order(3)),["buddy1"])
        self.obs["buddy1"]["enemies"] = [dict(prefab="spider",targeting_buddy=True)]
        self.assertFalse(self.order(4))

    def test_chop_active_suppresses_second_logger(self):
        self.miner.update(twigs=10,flint=2)
        self.logger.update(log=3)
        self.pos("buddy3",50)
        self.obs["buddy1"]["recipes"]["axe"] = self.wood
        self.rows["buddy3"]["current_task_board"]["tasks"] = [
            dict(id="cut",status="ready",target=dict(type="inventory",prefab="log",count=6))]
        self.assertFalse(self.order())

    def test_transfer_accounts_for_receivers_remaining_reserve(self):
        self.manager.update(log=1,rocks=4,goldnugget=1)
        self.logger.update(log=8)
        offer = self.order()["buddy3"]
        self.assertEqual((offer["prefab"],offer["count"]),("log",5))
        self.logger.update(log=3)
        self.manager.update(log=6)
        self.lab["ready"] = True
        self.assertEqual(self.order(4)["buddy2"]["type"],"structure")

    def test_ignores_meager_light_materials_or_forbidden_work(self):
        self.logger.update(twigs=2,flint=1)
        self.obs["buddy3"]["recipes"]["axe"] = self.wood
        self.assertNotEqual(self.order().get("buddy3",{}).get("prefab"),"axe")
        self.logger["twigs"] = 3
        self.assertFalse(self.order(2,{"buddy3":{"craft"}}))
        self.assertFalse(self.order(3,{"buddy3":{"work"}}))
        self.rows["buddy3"]["interaction"].update(instruction="先回来")
        self.assertFalse(self.order(4))
        self.rows["buddy3"]["interaction"].pop("instruction")
        self.obs["buddy3"]["world"]["world_id"] = "new"
        self.assertFalse(self.order(5))


if __name__ == "__main__":
    unittest.main()
