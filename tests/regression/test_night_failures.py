import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from team_capabilities.lab.night_failures import audit, pause_window


class NightFailuresTest(unittest.TestCase):
    def test_invocation_tags_exclude_raw_errors(self):
        from team_capabilities.planning.model_backend import invocation_outcome
        self.assertEqual(invocation_outcome(RuntimeError("Planning superseded by newer player intent")), "PlanningSuperseded")
        self.assertEqual(invocation_outcome(RuntimeError("External agent CLI timed out after 30s private")), "TimeoutError")
        self.assertEqual(invocation_outcome(RuntimeError("other private details")), "RuntimeError")

    def test_per_player_ready_stock_without_seeds_promises_or_double_counting(self):
        from team_capabilities.perception.buddy_household import personal_food
        from team_capabilities.lab.night_reflection import food_trend
        food = dict(prefab="meatballs",count=2,hunger_delta=62.5,health_delta=3,sanity_delta=5)
        obs = dict(buddy=dict(hunger=35,inventory=dict(meatballs=1,seeds=4,plantmeat=1,berries=1)),
                   foods=[food,food,dict(food,prefab="seeds"),dict(food,prefab="plantmeat",sanity_delta=-10),
                          dict(food,prefab="berries",stale=True),dict(food,prefab="cookedmeat")])
        stats = personal_food(obs)
        self.assertEqual(stats,dict(hunger=35,ready=62.5,total=97.5))
        now = {"buddy4":dict(prefab="wathgrithr",personal_food=stats)}
        old = {"buddy4":dict(prefab="wathgrithr",personal_food=dict(total=103))}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for world,day in (("other",8),("farm",9)):
                (folder/f"{world}-day{day:02d}-old.json").write_text(json.dumps(dict(world=world,day=day,observed=old)))
            self.assertNotIn("change",food_trend(folder,"farm",9,now)["buddy4"])
            (folder/"farm-day08-old.json").write_text(json.dumps(dict(world="farm",day=8,observed=old)))
            self.assertEqual(food_trend(folder,"farm",9,now)["buddy4"]["change"],-5.5)
            old["buddy4"].update(health=200, sanity=50, hunger=40.5)
            old["buddy4"]["personal_food"]["ready"]=62.5
            now["buddy4"].update(health=183, sanity=0, hunger=35)
            (folder/"farm-day08-old.json").write_text(json.dumps(dict(world="farm",day=8,observed=old)))
            diff = food_trend(folder,"farm",9,now)["buddy4"]
            self.assertEqual([diff[k+"_change"] for k in ("health","sanity","hunger","ready")],
                             [-17,-50,-5.5,0])
            now["buddy4"]["personal_food"]=personal_food(dict(buddy=obs["buddy"]))
            self.assertNotIn("change",food_trend(folder,"farm",9,now)["buddy4"])

    def test_latest_run_only_with_rotation_and_filtered_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "reflections"
            folder.mkdir()
            server = root / "server.log"
            server.write_text("[00:01:00]: Server Unpaused\n[00:02:00]: Server Paused\n"
                              "[00:03:00]: Loading world: reset\n[00:03:10]: Server Paused\n")
            now = 1800000000
            notice = folder / "stamp.notice"
            notice.touch()
            os.utime(notice, (now, now))
            self.assertEqual(pause_window(server,notice), (now-10, now))

            def utc(t):
                return datetime.fromtimestamp(now+t, timezone.utc).isoformat(timespec="microseconds")

            def row(t, **kwargs):
                rec = dict(utc=utc(t), slots=["a"], world_id="ours", lane="tasks", ok=False)
                return json.dumps({**rec, **kwargs})+"\n"

            (root / "model_calls.jsonl.1").write_text(row(-60)+row(-9,error_type="ValidationError"))
            (root / "model_calls.jsonl").write_text(
                row(-8)+row(-7,ok=True)+row(-6)+row(-5,lane="chat")+row(-4,world_id="other")
                +row(-3,slots=["b"])+row(-2,slots=["b"],error_type="PlanningSuperseded")
                +row(2)+"incomplete")
            db = sqlite3.connect(root / "decisions.sqlite3")
            try:
                db.execute("CREATE TABLE events (world,actor,kind,utc,detail)")
                for world,t in (("ours",-5),("ours",-30),("else",-4)):
                    db.execute("INSERT INTO events VALUES (?,?,?,?,?)",
                               (hashlib.sha256(world.encode()).hexdigest()[:16],"a","action_result",
                                utc(t),json.dumps(dict(status="failed",reason="sensitive details"))))
                db.commit()
            finally:
                db.close()
            result = audit(root,server,folder,"ours",8,"stamp",["a","b"])
            self.assertEqual(result["a"],dict(requests=4,failures=3,validation=1,invocation=2,
                                             consecutive=1,longest_streak=2,actions=1,reasons={"other":1}))
            self.assertEqual(result["b"]["requests"],1)
            self.assertEqual(result["b"]["cancelled"],1)
            self.assertEqual(result["b"]["invocation"],1)
            self.assertNotIn("sensitive details",(root/"night_failures"/"ours-day08-stamp.json").read_text())
            server.write_text("[00:05:00]: Server Unpaused\n")
            self.assertIsNone(audit(root,server,folder,"ours",8,"stamp",["a"]))
