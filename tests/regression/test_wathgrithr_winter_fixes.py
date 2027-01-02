"""Regression tests for Wigfrid pre-winter fixes:
1. Winter headgear + razor watched and promoted inside the 16 KB recipe snapshot budget.
2. Solo Wigfrid hound/icehound guard (wathgrithr_solo_guard) with helmet/shield/lightning-spear support.
3. LabEngine.restore(day) auto-archiving stale future checkpoints (> day).
"""
from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "Fern-DST/mods/team_capabilities/scripts"


def _run_lua(source: str) -> None:
    try:
        from tests.regression.test_wathgrithr_tallbird_duel import run_lua
    except ModuleNotFoundError:
        try:
            from regression.test_wathgrithr_tallbird_duel import run_lua
        except ModuleNotFoundError:
            from test_wathgrithr_tallbird_duel import run_lua
    run_lua(source)


class WigfridWinterRecipesTests(unittest.TestCase):
    def test_razor_pinned_and_winter_recipes_promoted_within_64_cap(self):
        actions = (SCRIPTS / "jev_companion_actions.lua").read_text(encoding="utf-8")
        default_part = actions.split("local DEFAULT_RECIPES={")[1].split("}")[0]
        wig_part = actions.split("local WATHGRITHR_RECIPES={")[1].split("}")[0]
        defaults = set(re.findall(r'"(\w+)"', default_part))
        wig = set(re.findall(r'"(\w+)"', wig_part))
        self.assertIn("razor", wig)
        for req in ("beefalohat", "winterhat", "earmuffshat", "heatrock"):
            self.assertIn(req, defaults)
        self.assertLessEqual(len(defaults | wig | {"trap"}), 64)

    def test_winter_ice_meatballs_catalog_covers_standard_meats(self):
        actions = (SCRIPTS / "jev_companion_actions.lua").read_text(encoding="utf-8")
        for expected in (
            '{product="meatballs",ingredients={"ice","ice","ice","meat"},cook_seconds=15}',
            '{product="meatballs",ingredients={"ice","ice","ice","monstermeat"},cook_seconds=15}',
            '{product="meatballs",ingredients={"carrot","carrot","green_cap","meat"},cook_seconds=15}',
            '{product="meatballs",ingredients={"carrot","carrot","green_cap","smallmeat"},cook_seconds=15}',
            '{product="meatballs",ingredients={"carrot","carrot","green_cap","drumstick"},cook_seconds=15}',
            '{product="bunnystew",ingredients={"ice","ice","ice","smallmeat"},cook_seconds=10}',
            '{product="bunnystew",ingredients={"drumstick","ice","ice","ice"},cook_seconds=10}',
        ):
            self.assertIn(expected, actions)
        from common import camp_work
        self.assertIn("bunnystew", camp_work.SAFE_MEALS)

    def test_winter_promotion_survives_16kb_snapshot_budget(self):
        actions_path = SCRIPTS / "jev_companion_actions.lua"
        world_path = SCRIPTS / "jev_companion_world.lua"
        src = actions_path.read_text(encoding="utf-8")
        defaults = "local DEFAULT_RECIPES=" + src.split("local DEFAULT_RECIPES=")[1].split("local NON_COMBAT_ALLY=")[0]
        watch = src[src.index("local WATHGRITHR_RECIPES="):src.index("local function prototype(")]
        _run_lua(
            f'assert(loadfile([==[{actions_path.as_posix()}]==]))\n'
            f'assert(loadfile([==[{world_path.as_posix()}]==]))\n'
            + defaults
            + "\n"
            + watch
            + """
            local a = {prefab = "wathgrithr"}
            -- Simulate snapshot promotions in late autumn / winter under 16 KB cap (~450B/recipe).
            for _, id in ipairs({"icebox", "meatrack", "tent", "sewing_kit",
                "razor", "earmuffshat", "winterhat", "beefalohat", "heatrock",
                "backpack", "axe"}) do
                watch(a, id)
            end
            assert(#a._jev_companion_recipes <= 64, "cap exceeded: "..tostring(#a._jev_companion_recipes))
            local bytes, kept = 0, {}
            for index = #a._jev_companion_recipes, 1, -1 do
                local id = a._jev_companion_recipes[index]
                if bytes + 480 <= 16000 then
                    kept[id] = true
                    bytes = bytes + 480
                end
            end
            for _, id in ipairs({"razor", "earmuffshat", "winterhat", "beefalohat", "heatrock",
                "wathgrithr_improvedhat", "wathgrithr_shield", "spear_wathgrithr"}) do
                assert(kept[id], "missing from 16KB budget: "..id)
            end
            """
        )


class WigfridSoloHoundGuardTests(unittest.TestCase):
    def test_solo_wigfrid_hound_and_icehound_guard(self):
        _run_lua("""
            local function yes() return true end
            local function no() return false end
            local nearby = {}
            local G = {
                EQUIPSLOTS = {HANDS = "hands", HEAD = "head", BODY = "body"},
                ACTIONS = {ATTACK = "ATTACK"},
                Ents = {},
                TheWorld = {state = {isday = true, isdusk = false, isnight = false, isfullmoon = false}},
                TheSim = {FindEntities = function() return nearby end},
                BufferedAction = function(a, target, action) return {doer = a, target = target, action = action} end,
            }
            local E = require("jev_companion_world").new(G)
            local function item(prefab, guid)
                return {
                    prefab = prefab, GUID = guid,
                    IsValid = yes, HasTag = no,
                    components = {equippable = {equipslot = "hands"}},
                }
            end
            local pushed = {}
            local inv = {items = {}, hands = nil, head = nil}
            function inv:GetEquippedItem(slot)
                if slot == "hands" then return self.hands end
                if slot == "head" then return self.head end
            end
            function inv:FindItem(fn)
                for _, i in ipairs(self.items) do if fn(i) then return i end end
            end
            function inv:FindItems(fn)
                local out = {}
                for _, i in ipairs(self.items) do if fn(i) then out[#out + 1] = i end end
                return out
            end
            function inv:Equip(i)
                if i.components.equippable.equipslot == "head" then self.head = i
                else self.hands = i end
            end

            local helm = item("wathgrithr_improvedhat", 10)
            helm.components.equippable.equipslot = "head"
            local helm_pct = 0.8
            helm.components.armor = {GetPercent = function() return helm_pct end}
            local winter_hat = item("beefalohat", 11)
            winter_hat.components.equippable.equipslot = "head"
            local shield = item("wathgrithr_shield", 12)
            local torch = item("torch", 13)
            inv.items = {helm, shield, torch}
            inv.head = winter_hat
            inv.hands = torch

            local temp = 25
            local a = {
                prefab = "wathgrithr", GUID = 1, IsValid = yes, HasTag = no,
                Transform = {GetWorldPosition = function() return 0, 0, 0 end},
                GetDistanceSqToInst = function(self, other)
                    local ax, _, az = self.Transform:GetWorldPosition()
                    local bx, _, bz = other.Transform:GetWorldPosition()
                    return (ax - bx)^2 + (az - bz)^2
                end,
                GetBufferedAction = function() return nil end,
                components = {
                    inventory = inv,
                    health = {currenthealth = 120, maxhealth = 200, IsDead = no, GetPercent = function(self) return self.currenthealth / self.maxhealth end},
                    hunger = {current = 80, max = 120},
                    temperature = {GetCurrent = function() return temp end},
                    combat = {InCooldown = no, SetTarget = function(self, t) self.target = t end, CanTarget = yes, IsAlly = no},
                    locomotor = {PushAction = function(_, act) pushed[#pushed + 1] = act end},
                },
            }
            local r = {buddy = a, player = a, is_self = true}

            local function mk_dog(prefab, guid, dist)
                local d = item(prefab, guid)
                d.components.health = {IsDead = no}
                d.components.combat = {target = a}
                d.Transform = {GetWorldPosition = function() return dist or 2, 0, 0 end}
                G.Ents[guid] = d
                return d
            end

            -- 1. Single winter icehound: swaps from beefalohat -> wathgrithr_improvedhat and equips wathgrithr_shield!
            local d1 = mk_dog("icehound", 101, 2)
            nearby = {d1}
            assert(E.guard_target(r, 1) == d1, "should intercept single icehound")
            assert(inv.head == helm, "should auto-equip wathgrithr_improvedhat over winter hat")
            E.guard_fight(r, d1, 1)
            assert(inv.hands == shield and pushed[#pushed].action == "ATTACK", "should equip wathgrithr_shield and attack")

            -- 2. Pack of 3 hounds/icehounds: allowed with battle gear & >= 25% HP (50+ HP) so Wigfrid
            --    does not stall in infinite escape deadlock on Day 21+ waves.
            local d2 = mk_dog("hound", 102, 3)
            local d3 = mk_dog("icehound", 103, 3.5)
            nearby = {d1, d2, d3}
            a.components.health.currenthealth = 59
            assert(E.guard_target(r, 2) == d1, "should handle 3-hound pack at 59 HP with helm + shield")
            a.components.health.currenthealth = 120

            -- 3. Pack of 4 hounds: yields to evade.
            local d4 = mk_dog("hound", 104, 4)
            nearby = {d1, d2, d3, d4}
            assert(not E.guard_target(r, 3), "should yield on 4-hound pack")

            -- 4. Mixed wave with firehound: yields to evade.
            local fire = mk_dog("firehound", 105, 3)
            nearby = {d1, fire}
            assert(not E.guard_target(r, 4), "should yield on firehound")

            -- 5. Night darkness without lit fire: yields so torch is not stowed.
            nearby = {d2}
            G.TheWorld.state.isnight = true
            assert(not E.guard_target(r, 5), "must not fight in night darkness without lit fire")

            -- 6. Night next to lit firepit: fights safely.
            local pit = {
                prefab = "firepit", GUID = 200, IsValid = yes, HasTag = no,
                Transform = {GetWorldPosition = function() return 1, 0, 0 end},
                components = {burnable = {IsBurning = yes}, fueled = {GetPercent = function() return 0.6 end}},
            }
            nearby = {d2, pit}
            assert(E.guard_target(r, 6) == d2, "should fight next to lit firepit at night")
            G.TheWorld.state.isnight = false

            -- 7. Freezing or critically injured: yields.
            nearby = {d2}
            temp = 1
            assert(not E.guard_target(r, 7), "should yield while freezing")
            temp = 25
            a.components.health.currenthealth = 40
            assert(not E.guard_target(r, 8), "should yield below 50 HP")
            a.components.health.currenthealth = 120

            -- 8. Explicit attack task active: yields.
            r.active = {op = "attack"}
            assert(not E.guard_target(r, 9), "should not interrupt explicit attack task")
            r.active = nil
            assert(E.guard_target(r, 10) == d2, "resumes guard once explicit task finishes")

            -- 9. Solo LabEngine binding (is_self=false, buddy==player) also uses wathgrithr_solo_guard;
            --    duo companion (is_self=false, buddy~=player, portal_auto=false) does NOT.
            local solo_lab = {buddy = a, player = a, is_self = false}
            assert(E.guard_target(solo_lab, 11) == d2, "solo LabEngine binding must trigger wathgrithr_solo_guard")
            local duo_peer = {buddy = a, player = item("wendy", 99), is_self = false, portal_auto = false}
            assert(not E.guard_target(duo_peer, 12), "non-self duo companion must not enter wathgrithr_solo_guard")

            -- 10. Distant lit firepit away from a real player wakes its firepit + campfirefire +
            --     firefx.light (firefx_light prefab) and restores zero-radius light via UpdateRadius().
            local sleep_log = {}
            local radius = 0
            local enabled = false
            local updated = 0
            local restore_cb = nil
            local fx_light = {
                IsValid = yes,
                entity = {SetCanSleep = function(_, flag) sleep_log.light = flag end},
                Light = {
                    GetRadius = function() return radius end,
                    Enable = function(_, on) enabled = on end,
                },
            }
            local fire_fx = {
                IsValid = yes,
                entity = {SetCanSleep = function(_, flag) sleep_log.fx = flag end},
                components = {firefx = {level = 3, light = fx_light, UpdateRadius = function() updated = updated + 1; radius = 4 end}},
            }
            local asleep_pit = {
                prefab = "firepit", GUID = 201, IsValid = yes, HasTag = no,
                Transform = {GetWorldPosition = function() return 2, 0, 0 end},
                entity = {SetCanSleep = function(_, flag) sleep_log.pit = flag end},
                DoTaskInTime = function(_, delay, fn) sleep_log.delay = delay; restore_cb = fn end,
                components = {
                    burnable = {IsBurning = yes, fxchildren = {fire_fx}},
                    fueled = {GetPercent = function() return 0.75 end},
                },
            }
            nearby = {asleep_pit}
            G.TheWorld.state.isnight = true
            a.LightWatcher = {IsInLight = function() return enabled and radius > 0 end}
            E.darkness_reflex(a, 15, solo_lab)
            assert(sleep_log.pit == false and sleep_log.delay == 60, "firepit must stay awake while lit nearby")
            assert(sleep_log.fx == false and sleep_log.light == false, "campfirefire and firefx.light must stay awake")
            assert(enabled == true and updated == 1 and radius == 4, "zero-radius sleeping firefx.light must restore radius")
            assert(restore_cb ~= nil, "firepit sleep restoration timer must be scheduled")
            restore_cb(asleep_pit)
            assert(sleep_log.pit == true and asleep_pit._buddy_fire_awake == nil, "firepit restores normal sleep after timer")
        """)


class LabEngineRestoreArchiveTests(unittest.TestCase):
    def test_restore_archives_stale_future_checkpoints_only(self):
        from team_capabilities.lab.engine import LabEngine

        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "engine"
            ckpt_root = run_dir / "checkpoints"
            for day in (19, 20, 21, 22):
                d = ckpt_root / str(day)
                (d / "save").mkdir(parents=True)
                (d / "save" / f"marker_{day}.txt").write_text(f"day-{day}", encoding="utf-8")
                (d / "status.json").write_text(
                    json.dumps({"character": "wathgrithr", "day": day, "phase": "day", "world_id": "W1"}),
                    encoding="utf-8",
                )

            eng = LabEngine(1, "wathgrithr", run_dir=run_dir)
            eng.master_dir.mkdir(parents=True, exist_ok=True)
            with patch.object(eng, "stop"), \
                 patch.object(eng, "_acquire"), \
                 patch.object(eng, "_prepare_cluster"), \
                 patch.object(eng, "_boot", return_value={"day": 20, "world_id": "W1"}):
                result = eng.restore(20)

            self.assertEqual(result["day"], 20)
            self.assertTrue((ckpt_root / "19" / "status.json").is_file())
            self.assertTrue((ckpt_root / "20" / "status.json").is_file())
            self.assertFalse((ckpt_root / "21").exists())
            self.assertFalse((ckpt_root / "22").exists())
            stale_21 = list(ckpt_root.glob("_stale_day21_*"))
            stale_22 = list(ckpt_root.glob("_stale_day22_*"))
            self.assertEqual(len(stale_21), 1)
            self.assertEqual(len(stale_22), 1)
            self.assertEqual((stale_21[0] / "save" / "marker_21.txt").read_text(encoding="utf-8"), "day-21")
            self.assertEqual((stale_22[0] / "save" / "marker_22.txt").read_text(encoding="utf-8"), "day-22")


if __name__ == "__main__":
    unittest.main()
