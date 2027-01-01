"""Offline checks only, no live room, account, microphone or real model."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import sys

from team_capabilities.broadcast.presenter import Inbox,game_summary
from team_capabilities.broadcast.server import open_client,make_server
from team_capabilities.broadcast.smoke import run
from team_capabilities.broadcast.state import PresenterState, read_state, presenter_slot
from team_capabilities.runtime.buddy_config import DEFAULT_CONFIG
from team_capabilities.voice.buddy_exchange import SoloRemarks


def single(slot,name):
    actor=dict(guid=42,prefab="wendy",health=100,health_max=150,sanity=120,sanity_max=200,
               hunger=100,hunger_max=150,inventory={"rocks":4,"private":78})
    obs=dict(buddy_name=name,buddy=actor,bound=True,world=dict(world_id="example",phase="day"),
             action=dict(op="work",args={"text":"private"}))
    return dict(members={slot:dict(ready=True,observation=obs,interaction=dict(enabled=True,mode="autonomous"))})


class DynamicPresenter(unittest.TestCase):
    def test_each_solo_role_and_privacy(self):
        with TemporaryDirectory() as folder:
            path=Path(folder)/"test.json"
            writer=PresenterState(path)
            inbox=Inbox(7)
            inbox.source=lambda:read_state(path)
            for slot,name in zip(("buddy1","buddy2","buddy3","buddy4"),("肥鱼","小克","阿吉","米妮")):
                writer.update(single(slot,name),DEFAULT_CONFIG)
                inbox.accept(7,"石头有多少")
                event=inbox.take()
                self.assertEqual(event["game"],dict(presenter=name,carried=dict(rocks=4),last_attempt="work"))
                self.assertNotIn("private",path.read_text())
                self.assertNotIn("example",path.read_text())
                self.assertFalse(inbox.preview(event["number"],"四块石头")["sent"])

    def test_switch_drops_old_drafts_and_queued_messages(self):
        with TemporaryDirectory() as folder:
            path=Path(folder)/"test.json"
            writer=PresenterState(path)
            inbox=Inbox(7)
            inbox.source=lambda:read_state(path)
            writer.update(single("buddy2","小克"),DEFAULT_CONFIG)
            inbox.accept(7,"背包有石头吗")
            event=inbox.take()
            inbox.accept(7,"还有多少木头")
            writer.update(single("buddy1","肥鱼"),DEFAULT_CONFIG)
            self.assertFalse(inbox.preview(event["number"],"四块石头")["accepted"])
            self.assertEqual(inbox.take(),{})
            writer.update(dict(single("buddy1","肥鱼"),paused=True),DEFAULT_CONFIG)
            self.assertEqual(read_state(path),(None,{}))
            writer.update(single("buddy1","肥鱼"),DEFAULT_CONFIG)
            with patch("team_capabilities.broadcast.state.time.time",return_value=1e10):
                self.assertEqual(read_state(path),(None,{}))

    def test_team_prefers_managed_host(self):
        rows={**single("buddy1","肥鱼")["members"],**single("buddy2","小克")["members"]}
        self.assertEqual(presenter_slot(rows),"buddy2")
        rows["buddy1"]["observation"]["host_manager"]=True
        self.assertEqual(presenter_slot(rows),"buddy1")

    def test_live_commentary_keeps_dedup_and_combat_silence(self):
        from unittest.mock import patch
        with patch.dict("os.environ",FERN_LIVE_COMMENTARY="1"):
            remarks=SoloRemarks()
        data=single("buddy1","肥鱼")
        remarks.update(data)
        remarks.sent("刚到家",0)
        self.assertFalse(remarks.allow("准备过冬",29))
        self.assertTrue(remarks.allow("准备过冬",30))
        self.assertFalse(remarks.allow("刚到家",31))
        data["members"]["buddy1"]["observation"]["action"]={"op":"attack"}
        remarks.update(data)
        self.assertFalse(remarks.allow("准备过冬",60))

    def test_asides_require_safety_and_cooldown(self):
        remarks=SoloRemarks()
        data=single("buddy4","米妮")
        row=data["members"]["buddy4"]
        remarks.update(data)
        self.assertTrue(remarks.optional("buddy4","总算有石头了",None))
        self.assertTrue(remarks.allow("总算有石头了",1))
        remarks.sent("总算有石头了",1)
        self.assertFalse(remarks.allow("还有金子",20))
        self.assertFalse(remarks.allow("总算有石头了",120))
        self.assertTrue(remarks.allow("还有金子",120))
        row["observation"]["escape"]=True
        remarks.update(data)
        self.assertFalse(remarks.allow("还有金子",120))
        row["interaction"]["messages"]=[{"source":"voice"}]
        remarks.update(data)
        self.assertFalse(remarks.optional("buddy4","还有金子",None))
        remarks.update(single("buddy3","阿吉"))
        self.assertTrue(remarks.allow("总算有石头了",121))


class LiveVoiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_voice_uses_host_and_stops_on_end(self):
        from team_capabilities.broadcast.receiver import RoomEvents
        from team_capabilities.broadcast.speaker import speak_reply
        from team_capabilities.broadcast.state import speaker_for
        with TemporaryDirectory() as folder, patch.dict("os.environ",TEAM_CAPABILITIES_TEXT_ONLY="0"):
            path=Path(folder)/"presenter.json"
            writer=PresenterState(path)
            writer.update(single("buddy1","肥鱼"),DEFAULT_CONFIG)
            q=Inbox(7)
            q.source=lambda:read_state(path)
            events=RoomEvents(q)
            q.accept(7,"背包里有几块石头？")
            n=q.take()["number"]
            calls=[]
            async def play(text,voice,**kw):
                calls.append((text,voice,kw["character"]))
                self.assertTrue(kw["valid"]())
                events.end()
                self.assertFalse(kw["valid"]())
                return False
            cloud=SimpleNamespace(play=play,selected=lambda k:k)
            async def say(text):
                return await speak_reply(q,n,text,cloud=cloud,speaker=lambda g:speaker_for(g,path))
            self.assertFalse((await say("背包里有几块石头？"))["spoken"])
            self.assertFalse((await say("还有四块石头。"))["spoken"])
            self.assertFalse((await say("还有四块石头。"))["spoken"])
            self.assertEqual(calls,[("还有四块石头。","buddy1","wendy")])

    async def test_no_live_voice_for_demo(self):
        with self.assertRaises(ValueError):
            make_server(Inbox(7),demo=True,speak=True)

    async def test_end_while_waiting_never_synthesizes(self):
        import asyncio
        from unittest.mock import AsyncMock
        from team_capabilities.broadcast.receiver import RoomEvents
        from team_capabilities.broadcast.speaker import speak_reply
        from team_capabilities.voice.playback_gate import GameActivity, PresenterGate
        with TemporaryDirectory() as folder, patch.dict("os.environ",TEAM_CAPABILITIES_TEXT_ONLY="0"):
            path=Path(folder)/"voice.lock"
            activity=GameActivity(path)
            activity.update(True)
            self.addCleanup(activity.update,False)
            q=Inbox(7)
            q.source=lambda:("session",{"presenter":"温蒂"})
            q.accept(7,"今天做锅吗")
            cloud=SimpleNamespace(play=AsyncMock(),selected=lambda slot:slot)
            job=asyncio.create_task(speak_reply(q,q.take()["number"],"还差一块炭",cloud=cloud,
                                     speaker=lambda gen:("buddy1","wendy"),gate=PresenterGate(path)))
            await asyncio.sleep(.02)
            self.assertFalse(job.done())
            RoomEvents(q).end()
            self.assertFalse((await asyncio.wait_for(job,2))["spoken"])
            cloud.play.assert_not_called()
            activity.update(False)

    async def test_two_process_priority(self):
        import asyncio
        from team_capabilities.voice.playback_gate import GameActivity, PlaybackGate
        # The presenter already has audio ready when a delayed game line arrives.
        child="""
import time,sys
from team_capabilities.voice.playback_gate import PresenterGate
gate=PresenterGate(sys.argv[1])
print('waiting',flush=True)
deadline=time.monotonic()+5
while not gate.acquire(False):
    if time.monotonic()>deadline:raise RuntimeError('timeout')
    time.sleep(.01)
try:print('presenter',flush=True)
finally:gate.release()
"""
        with TemporaryDirectory() as folder:
            path=Path(folder)/"voice.lock"
            game=PlaybackGate(path)
            activity=GameActivity(path)
            activity.update(True)
            proc=await asyncio.create_subprocess_exec(sys.executable,"-B","-c",child,str(path),
                                                     stdout=asyncio.subprocess.PIPE)
            try:
                self.assertEqual((await asyncio.wait_for(proc.stdout.readline(),8)).strip(),b"waiting")
                order=[]
                for who in ("wendy","wickerbottom"):
                    await asyncio.sleep(.09)
                    self.assertIsNone(proc.returncode)
                    self.assertTrue(game.acquire(False))
                    order.append(who)
                    game.release()
                activity.update(False)
                result=await asyncio.wait_for(proc.stdout.readline(),3)
                order.append(result.decode().strip())
                self.assertEqual(order,["wendy","wickerbottom","presenter"])
                self.assertEqual(await asyncio.wait_for(proc.wait(),3),0)
            finally:
                activity.update(False)
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()

    async def test_shared_gate(self):
        from team_capabilities.voice.playback_gate import PlaybackGate
        with TemporaryDirectory() as folder:
            game, presenter=[PlaybackGate(Path(folder)/"voice.lock") for _ in range(2)]
            self.assertTrue(game.acquire(False))
            self.assertFalse(presenter.acquire(False))
            game.release()
            self.assertTrue(presenter.acquire(False))
            presenter.release()

class TestPresenter(unittest.TestCase):
    def setUp(self):
        self.t=0
        self.inbox=Inbox(7,clock=lambda:self.t)

    def test_limits_commands_and_loopback(self):
        q=self.inbox
        for x in ("/buddy auto off","/buddy summon","https://example.org","x\nabc"):
            q.accept(7,x)
        q.accept(2,"不在本房")
        self.assertEqual(q.take(),{})
        q.accept(7,"几块石头")
        q.accept(7,"几块石头？")
        self.assertEqual(q.take()["number"],1)
        for n,s in ((2,"不在队列"),(1,"/buddy auto"),(1,"已执行"),(1,"长"*21)):
            self.assertFalse(q.preview(n,s)["accepted"])
        self.assertEqual(q.preview(1,"有两块！"),dict(accepted=True,draft="有两块!",sent=False))
        q.accept(7,"有两块!")
        self.t=31
        self.assertEqual(q.take(),{})

    def test_expiry_and_rate(self):
        q=self.inbox
        for i in range(150):q.accept(7,"提问"+str(i))
        self.assertEqual(len(q.messages),20)
        self.assertEqual(len(q.seen),128)
        n=q.take()["number"]
        self.t=29
        self.assertEqual(q.take(),{})
        self.t=61
        self.assertFalse(q.preview(n,"迟到了")["accepted"])
        self.assertEqual(q.take(),{})

    def test_read_only_summary(self):
        now=datetime.now(timezone.utc)
        event=dict(timestamp_utc=now.isoformat(),event="observation",enabled=True,
                   buddy_id="buddy2",inventory={"rocks":2,"private":99},position={},owner="private")
        with TemporaryDirectory() as tmp:
            f=Path(tmp)/"fixture.jsonl"
            content="\n".join(json.dumps(e) for e in (event,dict(event,buddy_id="buddy1",inventory={"rocks":42}),
                    dict(event,event="action_queued",op="work",args={"text":"private"})))
            f.write_bytes(content.encode())
            self.assertEqual(game_summary(f,now),dict(carried=dict(rocks=2),last_attempt="work"))
            self.assertEqual(game_summary(f,now+timedelta(minutes=2)),{})
            self.assertEqual(f.read_bytes(),content.encode())

    def test_private_settings(self):
        from team_capabilities.broadcast.receiver import settings, KEYS
        with TemporaryDirectory() as folder:
            path=Path(folder)/"config.txt"
            text="# example\n"+"\n".join(k+"="+v for k,v in zip(KEYS,["id","dummy==","28","owner","7"]))
            path.write_text(text,encoding="utf-8-sig")
            data,missing=settings(path)
            self.assertEqual(missing,[])
            self.assertEqual(data["BILI_ACCESS_KEY_SECRET"],"dummy==")
            path.write_text(text.replace("=28","="),encoding="utf8")
            self.assertEqual(settings(path)[1],["BILI_APP_ID"])
            path.write_text(text+"\nBILI_APP_ID=56",encoding="utf8")
            with self.assertRaises(ValueError):
                settings(path)

    def test_archive_room_and_replays(self):
        from team_capabilities.broadcast.receiver import RoomEvents
        with TemporaryDirectory() as folder:
            events=RoomEvents(self.inbox,folder)
            msg=SimpleNamespace(room_id=7,msg="种田了吗",msg_id="1",uname="private")
            events.accept(msg)
            events.accept(msg)
            msg.msg_id="2"
            events.accept(msg)
            msg.msg_id="3"
            msg.room_id=8
            events.accept(msg)
            msg.room_id=7
            msg.is_mirror=True
            events.accept(msg)
            self.assertEqual(len(self.inbox.messages),1)
            first=events.file
            lines=first.read_text(encoding="utf8").splitlines()
            self.assertEqual(len(lines),2)
            self.assertEqual(set(json.loads(lines[0])),{"received_utc","text"})
            events.end()
            msg.is_mirror=False
            msg.msg="两行\n测试"
            events.accept(msg)
            self.assertNotEqual(first,events.file)
            self.assertEqual(len(events.file.read_text(encoding="utf8").splitlines()),1)
            self.assertFalse(self.inbox.take())

    def test_callback_and_stop(self):
        class FakeLive:
            def __init__(self,**kw):pass
            def set_handler(self,h):self.h=h
        module=SimpleNamespace(OpenLiveClient=FakeLive,BaseHandler=object)
        with patch.dict(sys.modules,blivedm=module),patch.dict("os.environ",
           BILI_ACCESS_KEY_ID="mock",BILI_ACCESS_KEY_SECRET="mock",BILI_APP_ID="1",BILI_OWNER_CODE="mock"):
            c=open_client(self.inbox)
            msg=SimpleNamespace(room_id=7,msg="小克在吗",uname="private")
            c.h._on_open_live_danmaku(c,msg)
            self.assertEqual(self.inbox.take(),dict(number=1,comment="小克在吗"))
            c.h._on_open_live_end_live(c,msg)
            self.assertFalse(self.inbox.preview(1,"嗯")["accepted"])
        with self.assertRaises(ValueError):make_server(self.inbox,demo=True,connect=True)


class Smoke(unittest.IsolatedAsyncioTestCase):
    async def test_real_stdio_mock_input(self):
        result=await run()
        self.assertTrue(result["accepted"])
        self.assertFalse(result["sent"])
