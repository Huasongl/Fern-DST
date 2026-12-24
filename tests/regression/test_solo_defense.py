import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from team_capabilities.expedition import buddy_salvage19 as recovery
from . import test_solo_kitchen, test_solo_quarry
from .test_production_rules import recipe


class Kit(unittest.TestCase):
    def setUp(self):
        f = self.f = test_solo_kitchen.SoloKitchen()
        f.setUp()
        f.o["recipes"].update(
            spear=recipe("spear",dict(twigs=2,rope=1,flint=1),ready=False),
            rope=recipe("rope",dict(cutgrass=3),ready=True))

    def test_native_craft_once(self):
        f = self.f
        for part in ("rope","spear"):
            f.o["recipes"][part]["ready"]=True
            self.assertEqual(f.plan()["recipe_id"],part)
            self.assertEqual(f.action(),("craft",dict(recipe_id=part)))
            f.bag[part]=1
        self.assertNotEqual(f.plan().get("recipe_id"),"spear")
        del f.bag["spear"]
        f.o["equipment"].append(dict(prefab="spear",guid=75,usable=True,equipped=True))
        self.assertNotEqual(f.plan().get("recipe_id"),"spear")

    def test_gather_preserves_torch_materials(self):
        f=self.f
        f.bag.update(cutgrass=5)
        step=f.plan()
        self.assertEqual((step["prefab"],step["count"]),("cutgrass",8))
        f.o["escape"]=dict(status="escaping")
        self.assertIsNone(f.plan())


class Flower(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)
        f=self.f=test_solo_quarry.SoloQuarry()
        f.setUp()
        f.bag["abigail_flower"]=1
        f.b["items"]=[dict(guid=321,prefab="abigail_flower")]
        f.o["sampled_at"]=100
        self.s=recovery.Salvage(self.path)
        self.s.update(f.rows)
        f.o["sampled_at"]=101
        f.b.update(dead=True,items=[],inventory={})
        self.s.update(f.rows)
        f.b.update(dead=False,position=dict(x=0,z=0),inventory=dict(torch=1))
        f.o["sampled_at"]=104
        self.flower=dict(guid=321,prefab="abigail_flower",product="abigail_flower",
                         kind="pickup",distance=1,can_take=True,x=76,z=0)

    def test_six_hour_pause_then_receipt(self):
        f=self.f
        s=recovery.Salvage(self.path)
        with patch.object(recovery,"time",return_value=recovery.time()+21600):
            self.assertEqual(s.update(f.rows)["buddy1"]["type"],"move_to")
        self.assertEqual(set(s.drops[0]["items"]),{"abigail_flower"})
        f.o.update(sampled_at=5000,escape=dict(status="escaping"))
        self.assertFalse(s.update(f.rows))
        f.o.pop("escape")
        f.b["position"]["x"]=75
        f.o["nearby"]=[self.flower]
        self.assertEqual(s.update(f.rows)["buddy1"]["pickup_guid"],321)
        self.assertTrue(s.drops)
        f.b["inventory"]["abigail_flower"]=1
        s.update(f.rows)
        self.assertFalse(s.drops)
        self.assertFalse(recovery.Salvage(self.path).update(f.rows))

    def test_pinned_but_world_scoped(self):
        f=self.f
        records=self.s.drops+[dict(owner="buddy1",items={"log":[n]}) for n in range(1,22)]
        retained=recovery._retain_sites(records)
        self.assertEqual(len(retained),16)
        self.assertIn("abigail_flower",retained[0]["items"])
        f.o["world"]["world_id"]="new-world"
        self.assertFalse(self.s.update(f.rows))
        self.assertFalse(self.s.drops)

    def test_route_to_known_land_not_an_interpolated_midpoint(self):
        site=self.s.drops[0]
        site["pos"]=dict(x=49.38,z=-151.72)
        self.f.b["position"]=dict(x=60.33,z=-440.32)
        target=self.s.update(self.f.rows)["buddy1"]
        self.assertEqual(target,dict(type="move_to",arrival_radius=2.5,**site["pos"]))
        self.assertEqual(site["legs"],1)
        self.assertFalse(self.s.update(self.f.rows))

    def test_new_guid_recheck_unique_flower_only(self):
        f=self.f
        f.b.update(guid=99,position=dict(x=75,z=0))
        f.o["owner"]["guid"]=99
        f.o["nearby"]=[dict(self.flower,guid=i) for i in (111,222)]
        self.assertFalse(self.s.update(f.rows))
        f.o["nearby"].pop()
        self.assertEqual(self.s.update(f.rows)["buddy1"]["pickup_guid"],111)
