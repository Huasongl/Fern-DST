from copy import deepcopy
import unittest

from team_capabilities.camp.buddy_warehouse import check_storage, home_storage, storage_view
from .test_squad4_handoff_and_evening import make_squad4, sync_household
from .test_warehouse import box


class ReturnHomeStorage(unittest.TestCase):
    def setUp(self):
        self.rows = {k: v for k, v in make_squad4().items() if k in ("buddy1", "buddy2")}
        self.wendy, self.wicker = (r["observation"] for r in self.rows.values())
        for o in (self.wendy, self.wicker):
            o["owner"] = {"guid": 17}
            o["world"].update(phase="night")
            o["buddy"].update(in_light=True, free_slots=4, inventory=dict(log=14, torch=1))
            o.update(farm=dict(near_home=True, team_storage=True, has_supplies_bin=False))
            o["capabilities"].append("storage")
        self.wendy["containers"] = [box(11)]
        self.wicker["farm"].update(near_home=False, has_supplies_bin=True, supplies_bin=11)
        self.wicker["buddy"]["position"]["x"] = 120
        self.cfg = {"duo_wendy": True}
        sync_household(self.rows)

    def view(self, slot="buddy1"):
        return storage_view(self.rows, slot, self.cfg)

    def test_leave_materials_then_partner_collects_without_meeting(self):
        row = self.view()
        options = home_storage(row, "buddy1")
        self.assertEqual(options["deposit"], {"log": 8})
        check_storage({"tasks": [dict(type="deposit", prefab="log", count=8, container_guid=11)]}, row)
        self.assertNotIn("_duo_storage_peer", self.rows["buddy1"])
        self.assertFalse(home_storage(self.view("buddy2"), "buddy2"))
        self.wendy["farm"]["near_home"] = False
        self.wendy["buddy"]["position"]["x"] = 120
        self.wicker["buddy"].update(position=dict(x=1,z=0), inventory={"torch": 1})
        self.wicker["farm"]["near_home"] = True
        self.wicker["containers"] = [box(11, log=8)]
        sync_household(self.rows)
        receiver = self.view("buddy2")
        self.assertEqual(home_storage(receiver, "buddy2")["withdraw"], {"log": 8})
        take = dict(type="withdraw", prefab="log", count=4, container_guid=11)
        check_storage({"tasks": [take]}, receiver)
        self.wicker["containers"] = [box(11)]
        with self.assertRaises(ValueError):
            check_storage({"tasks": [take]}, receiver)

    def test_unsafe_or_stale_view_never_offers_materials(self):
        for edit in (dict(busy=True), dict(items_complete=False), dict(x=30), dict(guid=12)):
            self.wendy["containers"] = [dict(box(11), **edit)]
            self.assertFalse(home_storage(self.view(), "buddy1"))
        self.wendy["containers"] = [box(11)]
        self.wendy["buddy"]["in_light"] = False
        self.assertFalse(home_storage(self.view(), "buddy1"))
        self.wendy["buddy"]["in_light"] = True
        self.wicker["farm"]["seed_bin"] = 11
        self.assertFalse(home_storage(self.view(), "buddy1"))
        self.wicker["farm"].pop("seed_bin")
        self.wicker["owner"]["guid"] = 18
        self.assertFalse(home_storage(self.view(), "buddy1"))
        self.wicker["owner"]["guid"] = 17
        self.wicker["world"]["world_id"] = "other"
        self.assertFalse(home_storage(self.view(), "buddy1"))

    def test_uncommitted_materials_only_no_food_or_light_dump(self):
        self.wendy["buddy"]["inventory"].update(acorn=4, seeds=4, twigs=2, cutgrass=5)
        row = self.view()
        row["household"]["members"]["buddy1"]["available"] = dict(log=5, acorn=4, seeds=4)
        before = deepcopy(row)
        self.assertEqual(home_storage(row, "buddy1")["deposit"], {"log": 1})
        self.assertNotIn("deposit", home_storage(row, "buddy1", {"deposit"}))
        self.assertEqual(row, before)
        self.cfg = {}
        self.assertFalse(home_storage(self.view(), "buddy1"))

    def test_no_registration_does_not_offer_random_chest(self):
        self.wicker["farm"].update(has_supplies_bin=False, supplies_bin=None)
        self.assertEqual(set(home_storage(self.view(), "buddy1")), {"状态"})

    def test_pantry_retains_personal_food_and_requires_light(self):
        self.wendy["farm"].update(has_supplies_bin=True, shared_supplies=True, supplies_bin=11)
        self.wendy["buddy"]["inventory"].update(berries=6)
        self.wendy["foods"] = [dict(prefab="berries", count=6, hunger=9.375)]
        sync_household(self.rows)
        self.assertNotIn("berries", home_storage(self.view(), "buddy1").get("deposit", {}))
        self.wendy["equipment"] = [dict(prefab="torch", usable=True, equipped=True, fuel_percent=.8)]
        offered = home_storage(self.view(), "buddy1")["deposit"]["berries"]
        self.assertGreater(offered, 0)
        self.assertLessEqual(offered, 4)
        check_storage(dict(tasks=[dict(type="deposit", prefab="berries",
                                       count=offered, container_guid=11)]), self.view())
        self.wendy["buddy"]["hunger"] = 10
        sync_household(self.rows)
        self.assertNotIn("berries", home_storage(self.view(), "buddy1").get("deposit", {}))

    def test_cli_reflects_current_chest_on_resume(self):
        from .test_character_play import CharacterPlay
        from team_capabilities.runtime.buddy_config import for_roster, load_config
        from team_capabilities.planning.model_backend import BASE
        self.wicker.update(host_manager=True)
        self.wicker["buddy"]["guid"] = 17
        self.wendy["buddy"]["guid"] = 18
        f = CharacterPlay()
        f.setUp()
        f.rows, f.first = self.rows, self.rows["buddy1"]
        f.backend.local.cfg = for_roster(load_config(BASE / "team_config.example.json"), self.rows)
        key = "营地公箱（每次选一项，存取后重查）"
        p = f.prompt()
        self.assertEqual(p[key]["buddy1"]["container_guid"], 11)
        self.assertIn("不专程碰头", p["本局分工"])
        self.assertNotIn("约在安全火源旁停下交接", p["自主生存指南"])
        self.wendy["containers"][0]["busy"] = True
        self.assertNotIn(key, f.prompt("existing"))
