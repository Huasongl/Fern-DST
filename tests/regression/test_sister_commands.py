"""Wendy's live flower orders and the day 12 post-hound food drop."""
import unittest

from executor.board_contract import expand_assignment, validate_plan
from executor.companion_tasks import CompanionTasks, validate_target
from executor.team_runner import nearby_loot
from team_capabilities.survival.buddy_escape_guard import unsafe_pick
from . import test_solo_quarry


class SisterOrders(unittest.TestCase):
    def setUp(self):
        fixture = test_solo_quarry.SoloQuarry()
        fixture.setUp()
        self.o, self.row = fixture.o, fixture.row
        self.o.update(capabilities=["collect", "combat", "abigail_command"], sister_summoned=True,
                      sister_commands=dict(flower_guid=31, escape=True, dash_targets=[17]))
        self.o["buddy"].update(prefab="wendy", health=80, hunger=5, free_slots=3,
                               inventory={"abigail_flower":1}, position=dict(x=176,z=56))

    def plan(self, **kwargs):
        c = CompanionTasks()
        raw = dict(goal="指挥姐姐", tasks=[dict(id="call", type="abigail_command", priority=1, **kwargs)])
        c.adopt(validate_plan(expand_assignment(raw,self.row),self.row),self.o)
        return c

    def test_orders_and_receipt(self):
        for args in [dict(sister_action="escape"),dict(sister_action="dash",target_guid=17)]:
            c = self.plan(**args)
            t,op,sent = c.next_action(self.o)
            self.assertEqual((op,sent),("abigail_command",args))
            c.note_action(t, op, sent)
            receipt = dict(status="completed",reason="abigail_"+args["sister_action"],data=dict(target_guid=99))
            self.assertFalse(c.on_result(t["id"],receipt,self.o))
            receipt["data"]["target_guid"]=args.get("target_guid")
            self.assertTrue(c.on_result(t["id"],receipt,self.o))

    def test_expired_and_invalid(self):
        for args in [dict(sister_action="dash"),dict(sister_action="escape",target_guid=17),
                     dict(sister_action="dash",target_guid=True)]:
            with self.assertRaises(ValueError):
                validate_target(dict(type="abigail_command",**args))
        c = self.plan(sister_action="dash",target_guid=17)
        self.o["sister_commands"] = dict(reason="cooldown")
        self.assertEqual(c.next_action(self.o)[1:], ("needs_replan", {"reason":"sister_command_unavailable"}))

    def test_hound_drop(self):
        zone=dict(area=[5,2],source="live_threat",persistent=False,enemy_prefabs=["hound"],expires_in_s=60)
        drop=dict(x=169,z=50,kind="pickup",can_take=True,prefab="monstermeat",product="monstermeat",guid=7,distance=9.22)
        cow=dict(prefab="beefalo",hostile=False,targeting_buddy=False,targeting_owner=False,calm_herd=True)
        self.o.update(enemies=[cow],nearby=[drop],escape=False,guarding=False)
        self.assertFalse(unsafe_pick(self.o,drop,[zone]))
        for change in (dict(escape=True),dict(enemies=[dict(cow,calm_herd=False)]),
                       dict(enemies=[dict(cow,prefab="hound")]),dict(_team_claimed_guids=[7])):
            self.assertTrue(unsafe_pick(dict(self.o,**change),drop,[zone]))
        self.assertTrue(unsafe_pick(self.o,dict(drop,private=True),[zone]))
        self.assertTrue(unsafe_pick(self.o,drop,[dict(zone,persistent=True)]))
        self.o.update(enemies=[],world=dict(phase="dusk"))
        self.assertEqual(nearby_loot(self.o,None),7)
        self.o["buddy"]["inventory"]={}
        self.o.update(sister_commands=dict(reason="flower_missing"), nearby=[
            dict(drop,product="abigail_flower",prefab="abigail_flower",guid=8)])
        self.assertEqual(nearby_loot(self.o,None),8)
