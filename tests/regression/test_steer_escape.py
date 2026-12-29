import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from executor.team_runner import ActorRunner
from executor.companion_tasks import CompanionTasks
from executor.board_contract import expand_assignment, validate_plan
from . import test_solo_quarry


class EscapeSteering(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        f = test_solo_quarry.SoloQuarry()
        f.setUp()
        self.o = f.o
        self.o.update(capabilities=["move", "kite_to_landmark"], escape=dict(threat_prefab="hound"))
        self.o["buddy"].update(health=110, health_max=150)
        raw = dict(goal="撤离", tasks=[dict(id="exit", priority=1, type="kite_to_landmark",
                   target_landmark="hound_arena", x=26, z=30, camp_x=120, camp_z=120)])
        plan = validate_plan(expand_assignment(raw, f.row), f.row)
        self.actor = SimpleNamespace(plan=plan, tasks=CompanionTasks(), trace=Mock(),
                                     rpc=AsyncMock(return_value={"id": 99}))
        self.actor.tasks.adopt(plan, self.o)

    async def test_retreat_has_normal_receipt(self):
        await ActorRunner.steer_escape(self.actor, self.o, 77)
        self.assertEqual(self.actor.active, (99, "exit", "kite_to_landmark"))
        self.assertEqual(self.actor.rpc.await_args.kwargs["observation_id"], 77)

    async def test_directed_counter_requires_pursuit_and_equipment(self):
        self.actor.tasks = Mock()
        task = dict(id="fight",target=dict(type="attack",target_guid=77))
        self.actor.tasks.view.return_value = dict(execution_task_ids=["fight"], tasks=[task])
        self.actor.tasks.next_action.return_value = (task, "attack", dict(target_guid=77))
        self.o.update(world=dict(phase="dusk"), enemies=[dict(guid=77,prefab="hound",targeting_buddy=True)])
        await ActorRunner.steer_escape(self.actor, self.o, 1)
        self.o["equipment"] = [dict(equipped=True, usable=True, armor=.8),
                               dict(equipped=True, usable=True, damage=34)]
        await ActorRunner.steer_escape(self.actor, {**self.o, "enemies":[]}, 1)
        self.actor.rpc.assert_not_awaited()
        await ActorRunner.steer_escape(self.actor, self.o, 1)
        self.assertEqual(self.actor.active, (99, "fight", "attack"))

    async def test_guards(self):
        for patch in [dict(guarding=True), dict(escape=dict(threat_prefab="hound", fire=True)),
                      dict(escape=dict(threat_prefab="killerbee")), dict(buddy=dict(health=22,health_max=150))]:
            await ActorRunner.steer_escape(self.actor, {**self.o, **patch}, 77)
        self.actor.rpc.assert_not_awaited()

    async def test_ordinary_work_cannot_override_flight(self):
        self.actor.tasks = Mock()
        self.actor.tasks.view.return_value = dict(execution_task_ids=["axe"],
            tasks=[dict(id="axe",target=dict(type="inventory"))])
        await ActorRunner.steer_escape(self.actor, self.o, 77)
        self.actor.tasks.next_action.assert_not_called()
        self.actor.rpc.assert_not_awaited()
