import asyncio
import threading
from types import SimpleNamespace
from unittest import TestCase, IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from team_capabilities.combat.buddy_hunts import speculative_detour
from team_capabilities.execution.charcoal_window import opportunity
from team_capabilities.execution.independent_turns import IndependentTurns


def member():
    return dict(interaction=dict(enabled=True,mode="autonomous"), version="v1",intent_version="a",
                ready=True, observation=dict(token="life",world=dict(phase="day",world_id="farm"),
                buddy=dict(position=dict(x=7,z=0),hunger=60,hunger_max=100,health=100,health_max=100,
                           sanity=80,sanity_max=100),capabilities=["ignite_tree","collect"],
                equipment=[dict(prefab="torch",usable=True)], camp_work=dict(available=True,trees=[
                    dict(status="burning",guid=41,x=0,z=0), dict(status="ignitable",guid=42,x=14,z=0)])),
                current_task_board=dict(tasks=[dict(status="ready",target=dict(type="inventory",prefab="charcoal"))]))


class BurnAndHunt(TestCase):
    def test_second_isolated_tree_only(self):
        r = member()
        self.assertEqual(opportunity(r,set())[1]["远离火点的树"],[42])
        self.assertIsNone(opportunity(r,{"ignite_tree"}))
        tree = r["observation"]["camp_work"]["trees"][1]
        for x in (4,-7):
            tree["x"]=x
            self.assertIsNone(opportunity(r,set()))
        tree.update(x=14,unsafe_reason="camp")
        self.assertIsNone(opportunity(r,set()))

    def test_errands_away_from_fire_and_only_if_idle(self):
        row=member()
        obs=row["observation"]
        obs["nearby"]=[dict(guid=i,x=x,z=0,kind="pick",product="cutgrass") for i,x in enumerate((0,10,3,-7),1)]
        self.assertEqual(opportunity(row,{"ignite_tree"})[1]["顺路可复查"],[("cutgrass",2)])
        for change in (dict(active_task_id="retreat"),dict(paused=True),dict(ready=False),
                       dict(interaction=dict(row["interaction"],instruction="wait"))):
            self.assertIsNone(opportunity(dict(row,**change),set()))
        for opt in (dict(escape=True),dict(world=dict(phase="night")),dict(action=dict(status="running")),
                    dict(work_targets=[dict(products=["charcoal"])]),dict(enemies=[dict(hostile=True)]),
                    dict(buddy=dict(obs["buddy"],position=dict(x=3,z=0)))):
            self.assertIsNone(opportunity(dict(row,observation=dict(obs,**opt)),set()))

    def test_hunter_limits_speculative_legs_not_live_quarry(self):
        home, pos = dict(x=0,z=0),dict(x=39,z=0)
        mark=dict(x=53,z=0,kind="pond",remembered=True)
        self.assertTrue(speculative_detour(mark,pos,home,.3))
        self.assertTrue(speculative_detour(mark,home,home,.3))
        self.assertFalse(speculative_detour(dict(mark,recent_frogs=True),pos,home,.3))
        self.assertFalse(speculative_detour(dict(mark,x=26),pos,home,.3))
        self.assertFalse(speculative_detour(dict(mark,kind="frog",remembered=False),pos,home,.3))
        self.assertFalse(speculative_detour(mark,pos,home,.7))


class IndependentPlanning(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.gate=threading.Event()
        self.calls=[]
        self.actors=IndependentTurns()
        def plan(snapshot,slots,cancel):
            slot=slots[0]
            self.calls.append(slot)
            if slot=="buddy4":
                self.gate.wait(3)
            return None,None,{slot:{"kind":"task_board"}}
        self.client=SimpleNamespace(plan=plan,marker=lambda r: ("a",None,None,()),
                   camp=SimpleNamespace(goals=SimpleNamespace(reviewed=lambda k:None)),
                   _apply=AsyncMock(),review_after={},blocked_until={},burn_reviews={})
        self.snapshot=dict(members={k:member() for k in ("buddy4","buddy2")})

    async def asyncTearDown(self):
        self.gate.set()
        self.actors.stop()

    async def test_host_gets_plan_while_guard_is_waiting(self):
        dispatch=self.actors.dispatch
        await dispatch(self.client,self.snapshot,["buddy4"])
        await dispatch(self.client,self.snapshot,["buddy4","buddy2"])
        await asyncio.wait_for(self.actors.active["buddy2"].future,1)
        await dispatch(self.client,self.snapshot,[])
        self.assertEqual(set(self.client._apply.await_args.args[1]),{"buddy2"})
        self.assertFalse(self.actors.active["buddy4"].future.done())
        self.assertCountEqual(self.calls,["buddy2","buddy4"])
        self.gate.set()
        await self.actors.active["buddy4"].future
        await dispatch(self.client,self.snapshot,[])
        self.assertEqual(self.client._apply.await_count,2)

    async def test_changed_world_life_board_and_expired_fire(self):
        for key in ("world","token","version","burn","intent_version","ready"):
            row=member()
            self.snapshot["members"]["buddy2"]=row
            row["_burn_window"]=opportunity(row,set())
            await self.actors.dispatch(self.client,self.snapshot,["buddy2"])
            await self.actors.active["buddy2"].future
            if key=="burn":
                del row["_burn_window"]
            elif key in ("world","token"):
                row["observation"][key]={}
            else:
                row[key]=False
            await self.actors.dispatch(self.client,self.snapshot,[])
            self.client._apply.assert_not_awaited()

    async def test_pause_releases_slots_and_signals_cancel(self):
        await self.actors.dispatch(self.client,self.snapshot,["buddy4"])
        turn=self.actors.active["buddy4"]
        self.actors.stop()
        self.assertTrue(turn.cancel.is_set())
        self.assertFalse(self.actors.active)
        self.client._apply.assert_not_awaited()

    async def test_hungry_planner_stays_visible_during_cooldown(self):
        from pathlib import Path
        from unittest.mock import patch
        from .test_buddy_autonomy import SnapshotClient, make_squad4, fern_client, load_config
        rows = make_squad4()
        del rows["buddy3"]
        for slot, row in rows.items():
            row.update(intent_version=1, version="v1", review_reason=None, ready=True)
            row["observation"].update(owner=dict(guid=2),host_manager=slot=="buddy2")
            row["observation"]["buddy"].update(guid=int(slot[-1]))
        wendy = rows["buddy1"]
        wendy["observation"]["buddy"].update(hunger=23, hunger_max=150, inventory={"torch":2})
        cfg=load_config(Path(__file__).resolve().parents[2]/"team_config.example.json")
        cfg.update(default_backend={"type":"codex","session_mode":"persistent"},local_routines=True)
        for entry in cfg["buddies"].values():
            entry.pop("backend",None)
        with (patch.object(fern_client,"load_config",return_value=cfg),
              patch.object(fern_client,"buddy_slots",return_value=list(rows)),
              patch.object(fern_client.work,"buddy_slots",return_value=list(rows)),
              patch.object(fern_client,"review_cooldown",return_value=True)):
            client=fern_client.with_foraging(SnapshotClient)(rows)
            client.roles.take=AsyncMock(return_value=set())
            client.external_backend=object()
            client.plan=self.client.plan
            for actor in client.local_actors.values():
                actor.step=AsyncMock(return_value=False)
            snap=await client.rpc("get_planning_state")
            self.assertTrue(wendy["_avoid_blind_search"])
            self.assertTrue(wendy["ready"])
            await client._dispatch_independent(snap,["buddy1"])
            try:
                turn=client.individual.active["buddy1"]
                await turn.future
                client.first_snapshot=True
                snap=await client.rpc("get_planning_state")
                self.assertTrue(wendy["ready"])
                client._apply=AsyncMock()
                await client._dispatch_independent(snap,[])
                client._apply.assert_awaited_once()
                self.assertFalse(turn.cancel.is_set())
            finally:
                client.individual.stop()

    async def test_managed_trio_rechecks_once_and_yields_to_player(self):
        from pathlib import Path
        from unittest.mock import patch
        from .test_buddy_autonomy import SnapshotClient, make_squad4, fern_client, load_config
        rows = make_squad4()
        del rows["buddy3"]
        for slot,row in rows.items():
            row.update(intent_version=1,version="v1",review_reason=None,ready=True)
            obs=row["observation"]
            obs.update(owner=dict(guid=2),host_manager=slot=="buddy2")
            obs["buddy"].update(guid=int(slot[-1]))
        host=rows["buddy2"]
        host["observation"].update(member()["observation"])
        host["observation"]["buddy"].update(prefab="wickerbottom",inventory=dict(torch=1),guid=2)
        host["current_task_board"]=member()["current_task_board"]
        host["current_task_board"]["tasks"][0]["id"]="coal"
        cfg=load_config(Path(__file__).resolve().parents[2]/"team_config.example.json")
        cfg["default_backend"]={"type":"codex","session_mode":"persistent"}
        for entry in cfg["buddies"].values():
            entry.pop("backend",None)
        with (patch.object(fern_client,"load_config",return_value=cfg),
              patch.object(fern_client,"buddy_slots",return_value=list(rows)),
              patch.object(fern_client.work,"buddy_slots",return_value=list(rows))):
            client=fern_client.with_foraging(SnapshotClient)(rows)
            client.roles.take=AsyncMock(return_value=set())
            client.external_backend=object()
            client.plan=self.client.plan
            for actor in client.local_actors.values():
                actor.step=AsyncMock(return_value=False)
            snap=await client.rpc("get_planning_state")
            self.assertTrue(client.individual_enabled)
            self.assertIn("_burn_window",host)
            await client._dispatch_independent(snap,[])
            self.assertIn("buddy2",client.individual.active)
            client.individual.stop()
            client.first_snapshot=True
            await client.rpc("get_planning_state")
            self.assertNotIn("_burn_window",host)
            host["interaction"]["instruction"]="原地等一下"
            client.first_snapshot=True
            await client.rpc("get_planning_state")
            self.assertFalse(client.individual_enabled)
