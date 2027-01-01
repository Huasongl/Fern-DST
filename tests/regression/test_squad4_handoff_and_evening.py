"""Unit tests for Track A: 4-buddy handoff, tooth delivery, camp notes fallback, and Wathgrithr carnivore teamwork."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]

from .test_camp_roles import fixture
from .test_production_rules import recipe
from .test_warehouse import box
from team_capabilities.camp.buddy_camp import notes
from team_capabilities.survival.buddy_evening import teamwork
from team_capabilities.execution.buddy_forage import Forager
from team_capabilities.perception.buddy_household import Household
from team_capabilities.runtime.buddy_roles import Router
from team_capabilities.camp.buddy_stockpile import stockpile
from team_capabilities.combat.buddy_tooth_delivery import _room, delivery, pickup
from team_capabilities.camp.buddy_warehouse import handoff, handoffs_by_slot
from executor.board_contract import validate_plan
from executor.companion_tasks import CompanionTasks


def make_squad4():
    """Build a verified 4-buddy roster (buddy1 wendy, buddy2 wickerbottom, buddy3 winona, buddy4 wathgrithr)."""
    base = fixture()["members"]
    rows = {
        "buddy1": deepcopy(base["buddy1"]),
        "buddy2": deepcopy(base["buddy2"]),
        "buddy3": deepcopy(base["buddy1"]),
        "buddy4": deepcopy(base["buddy1"]),
    }
    specs = {
        "buddy1": ("wendy", "肥鱼", dict(x=2, z=0)),
        "buddy2": ("wickerbottom", "小克", dict(x=0, z=0)),
        "buddy3": ("winona", "阿吉", dict(x=-2, z=0)),
        "buddy4": ("wathgrithr", "小妮", dict(x=0, z=2)),
    }
    for slot, (prefab, name, pos) in specs.items():
        row = rows[slot]
        row["interaction"].update(enabled=True, mode="autonomous", goal="出生门建家，自主生存过冬", messages=[])
        row["current_task_board"] = {"tasks": []}
        row["camp_portal"] = dict(prefab="multiplayer_portal", x=0, z=0)
        row["ready"] = True
        row["paused"] = False
        row["active_task_id"] = None
        obs = row["observation"]
        obs["buddy_id"] = slot
        obs["buddy_name"] = name
        obs["bound"] = True
        obs["is_self"] = False
        obs["enemies"] = []
        obs["escape"] = False
        obs["perception"] = dict(hazards=[], pois=[])
        obs["world"].update(world_id="world-squad4", day=5, phase="day", season="autumn",
                            remaining_days_in_season=15, seconds_until_next_phase=240)
        obs["buddy"].update(
            prefab=prefab,
            position=dict(pos),
            health=140, health_max=150,
            hunger=140, hunger_max=150,
            sanity=140, sanity_max=150,
            dead=False,
            freezing=False,
            overheating=False,
            inventory={},
            items=[],
        )
        caps = list(obs.get("capabilities") or [])
        for cap in ("collect", "give_buddy", "craft", "home"):
            if cap not in caps:
                caps.append(cap)
        obs["capabilities"] = caps
        obs["places"] = dict(home=dict(x=0, z=0, id="home:1", anchor_id="building:88"), buildings=[])
        obs["structures"] = []
        obs["containers"] = []
        obs["nearby"] = []
        obs["recipes"] = {}

    b2_obs = rows["buddy2"]["observation"]
    for cap in ("storage", "place", "visit_building"):
        if cap not in b2_obs["capabilities"]:
            b2_obs["capabilities"].append(cap)
    b2_obs["farm"] = dict(near_home=True, has_seed_bin=False, has_supplies_bin=False)
    return rows


def sync_household(rows, now=10):
    hh = Household().update(rows, now)
    for row in rows.values():
        row["household"] = hh
    return hh


class WathgrithrEveningTeamworkTests(unittest.TestCase):
    def setUp(self):
        self.rows = make_squad4()
        for row in self.rows.values():
            row["observation"]["world"].update(phase="dusk", seconds_until_next_phase=90)
        # Make buddy4 (wathgrithr) hungry with no carried food
        self.rows["buddy4"]["observation"]["buddy"].update(hunger=40, hunger_max=120, inventory={})

    def test_wathgrithr_not_offered_berries_or_carrot(self):
        self.rows["buddy1"]["observation"]["buddy"]["inventory"] = dict(berries=6, carrot=6)
        self.rows["buddy2"]["observation"]["buddy"]["inventory"] = dict(berries=5, carrot=5)
        self.rows["buddy3"]["observation"]["buddy"]["inventory"] = dict(berries=4, carrot=4)
        sync_household(self.rows)
        hints = teamwork(self.rows)
        for slot in ("buddy1", "buddy2", "buddy3"):
            self.assertNotIn("可送余料", hints[slot], f"{slot} must not offer berries/carrot to wathgrithr")
        self.assertNotIn("可请求队友", hints["buddy4"])

    def test_wathgrithr_offered_meatballs_over_berries(self):
        self.rows["buddy1"]["observation"]["buddy"]["inventory"] = dict(berries=6, carrot=6)
        self.rows["buddy2"]["observation"]["buddy"]["inventory"] = dict(berries=4, meatballs=3)
        sync_household(self.rows)
        hints = teamwork(self.rows)
        offer = hints["buddy2"].get("可送余料")
        self.assertEqual(offer, dict(type="give_buddy", target_buddy_id="buddy4", prefab="meatballs", count=1))
        self.assertEqual(hints["buddy4"]["可请求队友"]["物品"], "meatballs")

    def test_wathgrithr_offered_cookedmeat_never_carrot(self):
        self.rows["buddy3"]["observation"]["buddy"]["inventory"] = dict(carrot=5, cookedmeat=3)
        sync_household(self.rows)
        hints = teamwork(self.rows)
        offer = hints["buddy3"].get("可送余料")
        self.assertEqual(offer, dict(type="give_buddy", target_buddy_id="buddy4", prefab="cookedmeat", count=1))

    def test_non_wathgrithr_still_receives_berries_or_carrot(self):
        # buddy4 is full, buddy3 (winona) is hungry, buddy1 has only berries/carrot
        self.rows["buddy4"]["observation"]["buddy"].update(hunger=110, hunger_max=120)
        self.rows["buddy3"]["observation"]["buddy"].update(hunger=40, hunger_max=150, inventory={})
        self.rows["buddy1"]["observation"]["buddy"]["inventory"] = dict(berries=5, carrot=4)
        sync_household(self.rows)
        hints = teamwork(self.rows)
        offer = hints["buddy1"].get("可送余料")
        self.assertEqual(offer, dict(type="give_buddy", target_buddy_id="buddy3", prefab="berries", count=1))


class Squad4HandoffTests(unittest.TestCase):
    def setUp(self):
        self.rows = make_squad4()
        self.b2_obs = self.rows["buddy2"]["observation"]
        self.b2_obs["recipes"]["firepit"] = recipe("firepit", dict(log=2, rocks=12), placement=True, ready=False)
        self.b2_obs["recipes"]["researchlab"] = recipe("researchlab", dict(log=4, rocks=4, goldnugget=1),
                                                       placement=True, ready=False)

    def test_wigfrid_tent_uses_recoverable_health_food_and_actual_light(self):
        from team_capabilities.execution.buddy_forage import first_guard
        r=self.rows["buddy4"]
        o=r["observation"]
        o["capabilities"].append("sleep_in_tent")
        o["world"].update(phase="dusk")
        o["buddy"].update(health=36,health_cap=50,health_max=200,hunger=100,hunger_max=120)
        o["structures"]=[dict(prefab="tent",x=2,z=1,guid=110)]
        sync_household(self.rows)
        self.assertEqual(first_guard(r,"buddy4",())["target_guid"],110)
        self.assertIsNone(first_guard(r,"buddy4",{"sleep_in_tent"}))
        o["buddy"]["health"]=50
        self.assertIsNone(first_guard(r,"buddy4",()))
        o["buddy"].update(health=36,hunger=40)
        self.assertIsNone(first_guard(r,"buddy4",()))
        o["buddy"]["hunger"]=110
        o["enemies"]=[dict(hostile=True,prefab="hound",distance=4)]
        self.assertIsNone(first_guard(r,"buddy4",()))
        o["enemies"]=[]
        o["world"].update(phase="night")
        o["equipment"]=[]
        self.assertIsNone(first_guard(r,"buddy4",()))
        o["equipment"]=[dict(prefab="torch",equipped=True,usable=True)]
        self.assertEqual(first_guard(r,"buddy4",())["type"],"sleep_in_tent")

    def test_wendy_sends_only_missing_silk_for_guard_tent(self):
        from team_capabilities.camp.buddy_warehouse import guard_silk
        w=self.rows["buddy1"]["observation"]
        g=self.rows["buddy4"]["observation"]
        w["buddy"]["inventory"]={"silk":4}
        g["buddy"]["inventory"]={"silk":5}
        sync_household(self.rows)
        self.assertEqual(guard_silk(self.rows),dict(type="give_buddy",target_buddy_id="buddy4",prefab="silk",count=1))
        w["enemies"]=[dict(hostile=True)]
        self.assertIsNone(guard_silk(self.rows))
        w["enemies"]=[]
        g["structures"]=[dict(prefab="tent")]
        self.assertIsNone(guard_silk(self.rows))

    def test_buddy3_and_buddy4_deliver_building_materials_with_dedup(self):
        # buddy1 is far away; buddy3 has logs, buddy4 has rocks
        self.rows["buddy1"]["observation"]["buddy"]["position"] = dict(x=40, z=40)
        self.rows["buddy3"]["observation"]["buddy"]["inventory"] = dict(log=10, twigs=2, cutgrass=5)
        self.rows["buddy4"]["observation"]["buddy"]["inventory"] = dict(rocks=12, log=2, twigs=2, cutgrass=5)
        self.rows["buddy2"]["observation"]["buddy"]["inventory"] = dict(log=2, twigs=2, cutgrass=5)
        sync_household(self.rows)

        # buddy1 is far -> handoff(rows) is {}, handoffs_by_slot picks buddy3 & buddy4
        self.assertEqual(handoff(self.rows), {})
        by_slot = handoffs_by_slot(self.rows)
        self.assertNotIn("buddy1", by_slot)
        self.assertEqual(by_slot["buddy3"], dict(type="give_buddy", target_buddy_id="buddy2", prefab="log", count=2))
        self.assertEqual(by_slot["buddy4"], dict(type="give_buddy", target_buddy_id="buddy2", prefab="rocks", count=10))

    def test_anti_duplication_across_buddy1_and_buddy3_for_same_deficit(self):
        # Only firepit needs log=2, rocks=12; remove researchlab recipe to isolate firepit log deficit
        self.b2_obs["recipes"].pop("researchlab")
        self.rows["buddy2"]["observation"]["buddy"]["inventory"] = dict(log=2, twigs=2, cutgrass=5)
        # Both buddy1 and buddy3 carry surplus log; buddy3 carries NO rocks
        self.rows["buddy1"]["observation"]["buddy"]["inventory"] = dict(log=10, twigs=2, cutgrass=5)
        self.rows["buddy3"]["observation"]["buddy"]["inventory"] = dict(log=10, twigs=2, cutgrass=5)
        self.rows["buddy4"]["observation"]["buddy"]["inventory"] = dict(rocks=8, twigs=2, cutgrass=5)
        sync_household(self.rows)

        by_slot = handoffs_by_slot(self.rows)
        # buddy1 satisfies the entire log=2 deficit for firepit
        self.assertEqual(by_slot["buddy1"], dict(type="give_buddy", target_buddy_id="buddy2", prefab="log", count=2))
        # buddy3 must NOT duplicate log delivery since promised already covers firepit's log need
        self.assertNotIn("buddy3", by_slot)
        # Reserve two rocks for the guard's own helm before sending the rest.
        self.assertEqual(by_slot["buddy4"], dict(type="give_buddy", target_buddy_id="buddy2", prefab="rocks", count=6))
        # Legacy handoff(rows) still returns buddy1's delivery
        self.assertEqual(handoff(self.rows), by_slot["buddy1"])

    def test_bulk_surplus_to_supplies_chest_for_buddy3_and_buddy4(self):
        self.b2_obs["recipes"] = {}
        self.b2_obs["farm"].update(has_seed_bin=True, has_supplies_bin=True, seed_bin=9, supplies_bin=11)
        self.b2_obs["containers"] = [box(9, 2), box(11, -2)]
        self.rows["buddy2"]["observation"]["buddy"]["inventory"] = dict(log=2, twigs=2, cutgrass=5)
        # buddy1 & buddy3 both have huge surplus log; buddy3 also has surplus rocks; buddy4 has surplus flint
        self.rows["buddy1"]["observation"]["buddy"]["inventory"] = dict(log=16, twigs=2, cutgrass=5)
        self.rows["buddy3"]["observation"]["buddy"]["inventory"] = dict(log=16, rocks=14, twigs=2, cutgrass=5)
        self.rows["buddy4"]["observation"]["buddy"]["inventory"] = dict(flint=16, twigs=2, cutgrass=5)
        sync_household(self.rows)

        by_slot = handoffs_by_slot(self.rows)
        # buddy1 delivers log=10; buddy3 sees free[log]+promised[log] > WORK[log] so switches to rocks=10
        self.assertEqual(by_slot["buddy1"], dict(type="give_buddy", target_buddy_id="buddy2", prefab="log", count=10))
        self.assertEqual(by_slot["buddy3"], dict(type="give_buddy", target_buddy_id="buddy2", prefab="rocks", count=10))
        self.assertEqual(by_slot["buddy4"], dict(type="give_buddy", target_buddy_id="buddy2", prefab="flint", count=8))

    def test_capacity_cap_stops_when_buddy2_reaches_12_slots(self):
        self.b2_obs["recipes"] = {}
        self.b2_obs["farm"].update(has_seed_bin=True, has_supplies_bin=True, seed_bin=9, supplies_bin=11)
        self.b2_obs["containers"] = [box(9, 2), box(11, -2)]
        # Give buddy2 11 distinct inventory slots (not containing log, rocks, or flint)
        inv = {f"item_{i}": 1 for i in range(11)}
        self.rows["buddy2"]["observation"]["buddy"]["inventory"] = inv
        self.rows["buddy1"]["observation"]["buddy"]["inventory"] = dict(log=16, twigs=2, cutgrass=5)
        self.rows["buddy3"]["observation"]["buddy"]["inventory"] = dict(rocks=16, twigs=2, cutgrass=5)
        self.rows["buddy4"]["observation"]["buddy"]["inventory"] = dict(flint=16, twigs=2, cutgrass=5)
        sync_household(self.rows)

        by_slot = handoffs_by_slot(self.rows)
        # Only 1 slot remaining -> buddy1 takes it, buddy3 and buddy4 are capped out
        self.assertEqual(list(by_slot.keys()), ["buddy1"])

        # At 12 slots -> nobody hands off
        inv["item_11"] = 1
        sync_household(self.rows)
        self.assertEqual(handoffs_by_slot(self.rows), {})


class Squad4ToothDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.rows = make_squad4()
        self.drop = dict(prefab="houndstooth", product="houndstooth", guid=77, distance=3,
                         kind="pickup", x=3, z=0)

    def refresh(self, count=0):
        hh = sync_household(self.rows, now=10)
        hh["hound_field"] = dict(count=count, armed=0, limit=3)
        return hh

    def test_buddy4_and_buddy3_pickup_and_delivery_and_buddy2_rejected(self):
        self.rows["buddy4"]["observation"]["nearby"] = [dict(self.drop)]
        self.rows["buddy3"]["observation"]["nearby"] = [dict(self.drop, guid=78)]
        self.rows["buddy2"]["observation"]["nearby"] = [dict(self.drop, guid=79)]
        self.refresh(count=1)

        # buddy2 is manager -> still rejected by pickup
        self.assertIsNone(pickup(self.rows["buddy2"], "buddy2"))
        # buddy4 and buddy3 can pick up houndstooth
        self.assertEqual(pickup(self.rows["buddy4"], "buddy4"),
                         dict(type="inventory", prefab="houndstooth", count=1, allow_search=False))
        self.assertEqual(pickup(self.rows["buddy3"], "buddy3"),
                         dict(type="inventory", prefab="houndstooth", count=1, allow_search=False))

        # Now buddy4 carries 2 teeth, buddy3 carries 1 tooth; room is 2 (limit 3 - count 1)
        self.rows["buddy4"]["observation"]["buddy"]["inventory"]["houndstooth"] = 2
        self.rows["buddy3"]["observation"]["buddy"]["inventory"]["houndstooth"] = 1
        self.refresh(count=1)
        self.assertEqual(delivery(self.rows, slot="buddy4"),
                         dict(type="give_buddy", target_buddy_id="buddy2", prefab="houndstooth", count=2))
        self.assertEqual(delivery(self.rows, slot="buddy3"),
                         dict(type="give_buddy", target_buddy_id="buddy2", prefab="houndstooth", count=1))
        self.assertIsNone(delivery(self.rows, slot="buddy2"))

    def test_room_counts_traps_across_all_4_buddies_and_warehouse_caps_teeth(self):
        # Trap carried by buddy3 and buddy4 reduces room across the whole squad
        self.rows["buddy3"]["observation"]["buddy"]["inventory"]["trap_teeth"] = 1
        self.rows["buddy4"]["observation"]["buddy"]["inventory"]["houndstooth"] = 2
        self.rows["buddy1"]["observation"]["buddy"]["inventory"]["houndstooth"] = 2
        self.refresh(count=0)
        # limit=3, count=0, buddy3 has 1 trap -> room=2
        self.assertEqual(_room(self.rows["buddy4"]), 2)

        # buddy2 also holds 1 tooth -> room drops to 1
        self.rows["buddy2"]["observation"]["buddy"]["inventory"]["houndstooth"] = 1
        self.refresh(count=0)
        self.assertEqual(_room(self.rows["buddy4"]), 1)

        # handoffs_by_slot deduplicates tooth delivery across buddy1 and buddy4:
        # buddy1 takes the 1 remaining slot, buddy4 does NOT over-deliver!
        self.rows["buddy2"]["observation"]["hound_field"] = dict(count=0, armed=0, limit=3)
        by_slot = handoffs_by_slot(self.rows)
        self.assertEqual(by_slot.get("buddy1"),
                         dict(type="give_buddy", target_buddy_id="buddy2", prefab="houndstooth", count=1))
        self.assertNotIn("buddy4", by_slot)

        # If buddy1 has 0 teeth and buddy3 has 1 tooth + buddy4 has 2 teeth with room=2:
        self.rows["buddy1"]["observation"]["buddy"]["inventory"] = {}
        self.rows["buddy2"]["observation"]["buddy"]["inventory"] = {}
        self.rows["buddy3"]["observation"]["buddy"]["inventory"] = dict(trap_teeth=1, houndstooth=1)
        self.rows["buddy4"]["observation"]["buddy"]["inventory"] = dict(houndstooth=2)
        self.refresh(count=0)
        by_slot = handoffs_by_slot(self.rows)
        self.assertEqual(by_slot.get("buddy3"),
                         dict(type="give_buddy", target_buddy_id="buddy2", prefab="houndstooth", count=1))
        self.assertEqual(by_slot.get("buddy4"),
                         dict(type="give_buddy", target_buddy_id="buddy2", prefab="houndstooth", count=1))


class Squad4EndToEndRouterCampForageTests(unittest.TestCase):
    def setUp(self):
        self.rows = make_squad4()
        self.b2_obs = self.rows["buddy2"]["observation"]
        self.b2_obs["recipes"]["firepit"] = recipe("firepit", dict(log=2, rocks=12), placement=True, ready=False)
        self.b2_obs["farm"].update(has_seed_bin=True, has_supplies_bin=True, seed_bin=9, supplies_bin=11)
        self.b2_obs["containers"] = [box(9, 2), box(11, -2)]
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.router = Router(self.tmp.name)

    def test_router_notes_forager_and_validate_plan_for_buddy3_and_buddy4(self):
        # buddy1 is away; buddy3 has logs for firepit, buddy4 has rocks for firepit
        self.rows["buddy1"]["observation"]["buddy"]["position"] = dict(x=45, z=0)
        self.rows["buddy2"]["observation"]["buddy"]["inventory"] = dict(log=2, twigs=2, cutgrass=5)
        self.rows["buddy3"]["observation"]["buddy"]["inventory"] = dict(log=10, twigs=2, cutgrass=5)
        self.rows["buddy4"]["observation"]["buddy"]["inventory"] = dict(rocks=10, twigs=2, cutgrass=5)

        self.router.update(self.rows, 20)
        hh = self.rows["buddy3"]["household"]
        self.assertEqual(hh["unload"], {})
        self.assertEqual(hh["unload_by_slot"]["buddy3"],
                         dict(type="give_buddy", target_buddy_id="buddy2", prefab="log", count=2))
        self.assertEqual(hh["unload_by_slot"]["buddy4"],
                         dict(type="give_buddy", target_buddy_id="buddy2", prefab="rocks", count=8))

        # buddy_camp.notes exposes 近家交接 for buddy3 & buddy4, and 待收物资 for buddy2
        advice = notes(dict(members=self.rows))
        self.assertEqual(advice["buddy3"]["近家交接"], hh["unload_by_slot"]["buddy3"])
        self.assertEqual(advice["buddy4"]["近家交接"], hh["unload_by_slot"]["buddy4"])
        self.assertNotIn("近家交接", advice["buddy1"])
        self.assertIn("待收物资", advice["buddy2"])
        for slot in ("buddy3", "buddy4"):
            for stale_field in ("闲时备货", "科学机器备料", "石火坑备料"):
                self.assertNotIn(stale_field, advice[slot])

        # Forager("buddy3") and Forager("buddy4") emit valid give_buddy plans passing validate_plan
        for slot, expected_prefab, expected_count in (("buddy3", "log", 2), ("buddy4", "rocks", 8)):
            plan = Forager(slot).patch(self.rows[slot], 20, manager=False)
            self.assertIsNotNone(plan, f"Forager({slot}) should emit give_buddy plan")
            validated = validate_plan(plan, self.rows[slot])
            target = validated["tasks"][0]["target"]
            self.assertEqual(target["type"], "give_buddy")
            self.assertEqual(target["target_buddy_id"], "buddy2")
            self.assertEqual(target["prefab"], expected_prefab)
            self.assertEqual(target["count"], expected_count)
            worker = CompanionTasks()
            worker.adopt(validated, self.rows[slot]["observation"])
            op, _ = worker.next_action(self.rows[slot]["observation"])[1:]
            self.assertEqual(op, "give_buddy")

    @patch.dict("os.environ", DST_BUDDY_CONFIG=str(ROOT / "team_config.example.json"))
    def test_supply_request_falls_back_to_buddy3_when_buddy1_dead_or_alerted(self):
        # Need researchlab materials (goldnugget/rocks/log) with buddy2 lacking them and no chests
        self.b2_obs["farm"].update(has_seed_bin=False, has_supplies_bin=False)
        self.b2_obs["containers"] = []
        self.b2_obs["recipes"] = {
            "researchlab": recipe("researchlab", dict(log=4, rocks=4, goldnugget=1), placement=True, ready=False),
        }
        self.rows["buddy2"]["observation"]["buddy"]["inventory"] = dict(log=2, twigs=2, cutgrass=5)
        self.rows["buddy1"]["observation"]["buddy"]["inventory"] = dict(log=2, twigs=2, cutgrass=5)
        self.rows["buddy3"]["observation"]["buddy"]["inventory"] = dict(log=2, twigs=2, cutgrass=5)
        self.rows["buddy4"]["observation"]["buddy"]["inventory"] = dict(log=2, twigs=2, cutgrass=5)
        # Keep buddy3 and buddy4 far from buddy2 so unload doesn't clear 科学机器备料
        for slot in ("buddy1", "buddy3", "buddy4"):
            self.rows[slot]["observation"]["buddy"]["position"] = dict(x=20, z=0)

        # Case 1: buddy1 healthy -> buddy1 receives 科学机器备料
        self.router.update(self.rows, 30)
        advice_healthy = notes(dict(members=self.rows))
        self.assertIn("科学机器备料", advice_healthy["buddy1"])
        self.assertNotIn("科学机器备料", advice_healthy["buddy3"])

        # Case 2: buddy1 dead -> falls back to buddy3!
        self.rows["buddy1"]["observation"]["buddy"]["dead"] = True
        self.router.update(self.rows, 31)
        advice_dead = notes(dict(members=self.rows))
        self.assertNotIn("buddy1", advice_dead)
        self.assertIn("科学机器备料", advice_dead["buddy3"])

        # Case 3: buddy1 alive but alerted (low hunger) -> falls back to buddy3!
        self.rows["buddy1"]["observation"]["buddy"]["dead"] = False
        self.rows["buddy1"]["observation"]["buddy"]["hunger"] = 10
        self.router.update(self.rows, 32)
        self.assertIn("buddy1", self.rows["buddy2"]["household"]["alerts"])
        advice_alert = notes(dict(members=self.rows))
        self.assertIn("科学机器备料", advice_alert["buddy3"])


if __name__ == "__main__":
    unittest.main()
