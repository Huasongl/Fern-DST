import unittest

from team_capabilities.runtime.buddy_config import (
    DEFAULT_CONFIG, camp_manager_slots, for_roster, restricted_actions_for,
)


class SoloWendy(unittest.TestCase):
    def test_ignition_checks_observation_and_explicit_permissions(self):
        from team_capabilities.execution.buddy_action_validator import validate_action
        tree = dict(status="ignitable",guid=55)
        torch = dict(prefab="torch",usable=True)
        obs = dict(camp_work=dict(available=True,trees=[tree]),capabilities=["ignite_tree"],equipment=[torch])
        def allowed(guid, **kw):
            return validate_action(dict(type="ignite_tree",tree_guid=guid),
                                   slot="buddy1",obs=obs,role="forager",**kw)["ok"]
        self.assertTrue(allowed(55))
        self.assertFalse(allowed(56))
        self.assertFalse(allowed(55,restricted_actions=["ignite_tree"]))
        torch["usable"]=False
        self.assertFalse(allowed(55))
        torch["usable"]=True
        for status in ("unsafe","burning","burnt"):
            tree["status"]=status
            self.assertFalse(allowed(55))
        tree["status"]="ignitable"
        obs["capabilities"]=[]
        self.assertFalse(allowed(55))

    def test_old_defaults_migrate_but_custom_deny_survives(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from team_capabilities.runtime.buddy_config import load_config, DEFAULT_FORAGER_BLOCKED
        with TemporaryDirectory() as tmp:
            file = Path(tmp)/"team.json"
            file.write_text(json.dumps({"buddies":{
                "buddy1":{"restricted_actions":[*DEFAULT_FORAGER_BLOCKED,"ignite_tree"]},
                "buddy2":{"restricted_actions":["ignite_tree"]}}}), encoding="utf8")
            cfg = load_config(file)
            self.assertEqual(restricted_actions_for("buddy1",cfg),set(DEFAULT_FORAGER_BLOCKED))
            self.assertEqual(restricted_actions_for("buddy2",cfg),{"ignite_tree"})

    def test_host_only(self):
        obs = dict(host_manager=True, buddy=dict(prefab="wendy", guid=30), owner=dict(guid=30))
        members = {"buddy1": {"observation": obs}}
        cfg = for_roster(DEFAULT_CONFIG, members)
        self.assertEqual(camp_manager_slots(cfg), ("buddy1",))
        self.assertNotIn("ignite_tree", restricted_actions_for("buddy1", cfg))
        self.assertNotIn("ignite_tree", restricted_actions_for("buddy1", DEFAULT_CONFIG))
        self.assertIs(for_roster(DEFAULT_CONFIG, {**members, "buddy2": {}}), DEFAULT_CONFIG)
        for change in (dict(host_manager=False), dict(is_self=True), dict(owner=dict(guid=42)),
                       dict(buddy=dict(guid=30, prefab="wilson"))):
            others = {"buddy1": {"observation": {**obs, **change}}}
            self.assertIs(for_roster(DEFAULT_CONFIG, others), DEFAULT_CONFIG)
