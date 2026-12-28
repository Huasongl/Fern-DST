"""Four independent torches, shared tree reservations and next-day recovery."""
import unittest
from pathlib import Path

from executor.board_contract import validate_plan
from executor.companion_tasks import CompanionTasks
from team_capabilities.camp.buddy_camp_dispatch import CampDispatch
from team_capabilities.runtime.buddy_config import for_roster, load_config, restricted_actions_for
from .test_squad4_handoff_and_evening import make_squad4, sync_household


class NightCharcoal(unittest.TestCase):
    def setUp(self):
        self.rows = make_squad4()
        self.camp = CampDispatch()
        for i, (slot, row) in enumerate(self.rows.items(), 1):
            o = row["observation"]
            o.update(host_manager=slot == "buddy2", owner=dict(guid=22))
            o["world"].update(day=5, phase="night", seconds_until_next_phase=45)
            o["buddy"].update(guid=20+i, position=dict(x=60*i, z=0), in_light=True,
                              hunger=39, inventory=dict(torch=1, axe=1))
            o["equipment"] = [dict(prefab="torch", guid=50+i, equipped=True, usable=True, fuel_percent=1),
                              dict(prefab="axe", guid=60+i, usable=True, tools=["CHOP"])]
            o["capabilities"] += ["ignite_tree", "work", "equip", "move"]
            o["camp_work"] = dict(available=True, charcoal_scan_radius=8, trees=[
                dict(guid=100+i, status="ignitable", prefab="evergreen", x=60*i+6, z=0, distance=6)])
        self.cfg = for_roster(load_config(Path(__file__).resolve().parents[2] / "team_config.example.json"), self.rows)
        self.limits = {s: restricted_actions_for(s, self.cfg) for s in self.rows}

    def plan(self, now):
        sync_household(self.rows, now)
        self.camp.plan(self.rows, now, self.limits, cfg=self.cfg)
        return {s: t for s, (_, t) in self.camp.orders.items()}

    def fires(self, now):
        return {s: t["tree_guid"] for s, t in self.plan(now).items() if t["type"] == "ignite_tree"}

    def accept(self, slot, now):
        row = self.rows[slot]
        board = self.camp.board(slot, row)
        self.assertIsNotNone(board, slot)
        runner = CompanionTasks()
        runner.adopt(validate_plan(board, row), row["observation"])
        op, args = runner.next_action(row["observation"])[1:]
        self.camp.accepted(slot, row, board["tasks"][0], now)
        return op, args

    def _wood_batch(self):
        for row in self.rows.values():
            o = row["observation"]
            o["world"].update(day=2, phase="day", seconds_until_next_phase=205)
            o["buddy"]["hunger"] = 110
            o["camp_work"]["trees"] = []
            o["places"]["buildings"] = [dict(id="building:88", prefab="researchlab", status="observed",
                                               x=0, z=0, guid=88)]
        self.rows["buddy3"]["observation"]["buddy"]["inventory"]["goldnugget"] = 2
        row = self.rows["buddy2"]
        o = row["observation"]
        o["buddy"]["inventory"].update(charcoal=3, log=5, twigs=2, flint=1, cutgrass=2)
        o["equipment"][0]["equipped"] = False
        o["equipment"][1]["equipped"] = True
        tree = dict(guid=888, status="burnt", prefab="evergreen", x=126, z=0, distance=6)
        o["camp_work"]["trees"] = [tree]
        o["work_targets"] = [dict(tree, work="CHOP", products=["charcoal"], remaining=1)]
        row["current_task_board"]["tasks"] = [dict(id="bulk_wood", title="建家短采", status="ready",
            priority=1, focus=True, target=dict(type="inventory", prefab="log", count=9, allow_search=False))]
        return row, o

    def test_after_lab_recover_charcoal_between_log_actions(self):
        row, o = self._wood_batch()
        self.assertNotIn("buddy2",self.plan(100))
        self.assertIn("附近可收炭",row["_goal_queue"])
        task=row["current_task_board"]["tasks"][0]
        self.assertEqual((task["id"],task["status"]),("bulk_wood","ready"))
        task["status"]="done"
        self.assertEqual(self.plan(101)["buddy2"]["prefab"], "charcoal")
        self.assertEqual(self.accept("buddy2",101), ("work",dict(target_guid=888, work="CHOP")))

    def test_no_blind_or_stale_charcoal_swap(self):
        row, o = self._wood_batch()
        self.assertNotIn("buddy2", self.plan(100))
        self.assertIn("附近可收炭",row["_goal_queue"])
        o["work_targets"] = []
        self.assertNotIn("buddy2",self.camp.orders)
        self.assertNotIn("buddy2",self.plan(101))
        self.assertNotIn("附近可收炭",row["_goal_queue"])
        row, o = self._wood_batch()
        row["current_task_board"]["tasks"][0]["status"]="in_progress"
        row["active_task_id"]="bulk_wood"
        self.assertNotIn("buddy2",self.plan(101.5))
        row.pop("active_task_id")
        o["action"] = dict(status="running")
        self.assertNotIn("buddy2",self.plan(102))
        o["action"] = {}
        self.assertNotIn("buddy2",self.plan(102.5))
        row["current_task_board"]["tasks"][0]["id"] = "player_logs"
        self.assertNotIn("buddy2",self.plan(103))
        row, o = self._wood_batch()
        self.rows["buddy4"]["observation"]["buddy"]["inventory"]["charcoal"] = 3
        self.assertNotIn("buddy2",self.plan(104))
        self.assertNotIn("附近可收炭",row["_goal_queue"])

    def test_four_fires_return_to_own_sites_and_chop(self):
        self.assertEqual(self.fires(100), {s: 100+i for i, s in enumerate(self.rows, 1)})
        for i, s in enumerate(self.rows, 1):
            self.assertEqual(self.accept(s, 100), ("ignite_tree", dict(tree_guid=100+i)))
            self.rows[s]["observation"]["camp_work"]["trees"][0]["status"] = "burning"
        self.plan(101)
        for row in self.rows.values():
            o = row["observation"]
            o["world"].update(day=6, phase="day", seconds_until_next_phase=245)
            o["camp_work"]["trees"] = []
            o["buddy"].update(hunger=100, position=dict(x=o["buddy"]["position"]["x"]+40,z=0))
        orders = self.plan(155)
        for i, s in enumerate(self.rows, 1):
            self.assertEqual(orders.get(s), dict(type="move_to", x=60*i, z=0, arrival_radius=3))
            o = self.rows[s]["observation"]
            o["buddy"]["position"]["x"] = 60*i
            o["equipment"][0]["equipped"] = False
            o["equipment"][1]["equipped"] = True
            tree = dict(guid=100+i, status="burnt", prefab="evergreen", x=60*i+6, z=0, distance=6)
            o["camp_work"]["trees"] = [tree]
            o["work_targets"] = [dict(tree, work="CHOP", products=["charcoal"], remaining=1)]
        orders = self.plan(165)
        for i, s in enumerate(self.rows, 1):
            self.assertEqual(orders.get(s, {}).get("prefab"), "charcoal", s)
            self.assertEqual(self.accept(s,165), ("work",dict(target_guid=100+i, work="CHOP")))

    def test_daytime_lead_can_light_before_an_axe_and_continue_at_dusk(self):
        for row in self.rows.values():
            o = row["observation"]
            o["world"].update(day=1, phase="day", seconds_until_next_phase=170)
            o["buddy"].update(hunger=112,inventory=dict(torch=1))
            o["equipment"] = [o["equipment"][0]]
        self.rows["buddy2"]["observation"]["buddy"]["inventory"]["cutstone"]=2
        self.assertEqual(self.fires(100), {"buddy2":102})
        self.assertEqual(self.accept("buddy2",100)[0],"ignite_tree")
        self.assertIn(102,self.camp.projects.shift.overnight)
        for row in self.rows.values():
            row["observation"]["world"].update(phase="dusk",seconds_until_next_phase=65)
        trees=self.rows["buddy2"]["observation"]["camp_work"]["trees"]
        trees[0]["status"]="burning"
        trees.append(dict(trees[0],guid=302,status="ignitable",x=114))
        self.assertEqual(self.fires(105), {"buddy2":302})

    def test_shared_quota_and_next_tree_without_waiting_a_minute(self):
        self.rows["buddy1"]["observation"]["buddy"]["inventory"]["charcoal"] = 1
        for s in self.fires(100):
            self.accept(s,100)
        self.assertEqual(len(self.camp.projects.shift.overnight), 4)
        for i, row in enumerate(self.rows.values(), 1):
            trees = row["observation"]["camp_work"]["trees"]
            trees[0]["status"] = "burning"
            trees.append(dict(trees[0], status="ignitable", guid=200+i, x=60*i-6))
        fires = self.fires(105)
        self.assertEqual(len(fires), 1)
        self.accept(next(iter(fires)),105)
        self.assertFalse(self.fires(106))

    def test_empty_camp_can_light_near_home_but_protect_actual_buildings(self):
        for row, (dx, dz) in zip(self.rows.values(), [(1, 0), (-1, 0), (0, 1), (0, -1)]):
            o = row["observation"]
            o["world"]["day"] = 1
            o["buddy"]["position"].update(x=5*dx, z=5*dz)
            o["camp_work"]["trees"][0].update(x=11*dx, z=11*dz)
        self.assertEqual(len(self.fires(100)), 4)
        for row in self.rows.values():
            row["observation"]["places"]["buildings"] = [dict(prefab="campfire", x=0, z=0, status="observed")]
        self.assertFalse(self.fires(101))

    def test_do_not_duplicate_tree_or_light_near_established_camp(self):
        for row in self.rows.values():
            row["observation"]["camp_work"]["trees"][0]["guid"] = 500
        self.assertEqual(len(self.fires(100)), 1)
        for row in self.rows.values():
            o = row["observation"]
            o["buddy"]["position"]["x"] = 20
            o["camp_work"]["trees"][0]["x"] = 26
            o["places"]["buildings"]=[dict(prefab="researchlab",x=0,z=0,status="observed")]
        self.assertFalse(self.fires(101))

    def test_recheck_and_opt_out(self):
        self.assertEqual(len(self.fires(100)), 4)
        for s, row in self.rows.items():
            row["observation"]["equipment"][0]["fuel_percent"] = .1
            self.assertIsNone(self.camp.board(s, row))
            row["observation"]["equipment"][0]["fuel_percent"] = 1
        self.cfg["controlled_charcoal"] = False
        self.assertFalse(self.fires(102))
        self.cfg["controlled_charcoal"] = True
        self.rows["buddy1"]["observation"]["world"]["israining"] = True
        self.rows["buddy2"]["observation"]["buddy"]["hunger"] = 12
        self.rows["buddy3"]["observation"]["escape"] = True
        self.rows["buddy4"]["observation"]["camp_work"]["trees"][0]["unsafe_reason"] = "near_structure"
        self.assertFalse(self.fires(103))
