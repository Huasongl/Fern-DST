import unittest

from team_capabilities.runtime.buddy_config import (
    DEFAULT_CONFIG, camp_manager_slots, for_roster, restricted_actions_for,
)


class SoloWendy(unittest.TestCase):
    def test_host_only(self):
        obs = dict(host_manager=True, buddy=dict(prefab="wendy", guid=30), owner=dict(guid=30))
        members = {"buddy1": {"observation": obs}}
        cfg = for_roster(DEFAULT_CONFIG, members)
        self.assertEqual(camp_manager_slots(cfg), ("buddy1",))
        self.assertNotIn("ignite_tree", restricted_actions_for("buddy1", cfg))
        self.assertIn("ignite_tree", restricted_actions_for("buddy1", DEFAULT_CONFIG))
        self.assertIs(for_roster(DEFAULT_CONFIG, {**members, "buddy2": {}}), DEFAULT_CONFIG)
        for change in (dict(host_manager=False), dict(is_self=True), dict(owner=dict(guid=42)),
                       dict(buddy=dict(guid=30, prefab="wilson"))):
            others = {"buddy1": {"observation": {**obs, **change}}}
            self.assertIs(for_roster(DEFAULT_CONFIG, others), DEFAULT_CONFIG)
