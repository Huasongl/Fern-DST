"""Wigfrid's active tallbird hunt, exercised against the actual Lua 5.1 module."""
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import unittest


HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parents[1] / "Fern-DST/mods/team_capabilities/scripts"
DUEL = SCRIPTS / "jev_tallbird_duel.lua"


def run_dll(path, source):
    """Use an isolated Lua state per case, including on 64-bit Windows."""
    lib = ctypes.CDLL(str(path))
    ptr, string, integer = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int
    for name, result, args in (
        ("luaL_newstate", ptr, []),
        ("luaL_openlibs", None, [ptr]),
        ("luaL_loadstring", integer, [ptr, string]),
        ("lua_pcall", integer, [ptr, integer, integer, integer]),
        ("lua_tolstring", string, [ptr, integer, ptr]),
        ("lua_close", None, [ptr]),
    ):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, args
    state = lib.luaL_newstate()
    if not state:
        raise MemoryError("luaL_newstate")
    try:
        lib.luaL_openlibs(state)
        if lib.luaL_loadstring(state, source.encode()) or lib.lua_pcall(state, 0, 0, 0):
            error = lib.lua_tolstring(state, -1, None)
            raise AssertionError((error or b"Lua error").decode(errors="replace"))
    finally:
        lib.lua_close(state)


def run_lua(source):
    code = (
        'assert(_VERSION == "Lua 5.1", _VERSION)\n'
        f'package.path = [[{SCRIPTS.as_posix()}/?.lua;]] .. package.path\n'
        + source
    )
    if os.environ.get("LUA51_DLL"):
        return run_dll(os.environ["LUA51_DLL"], code)
    try:
        from lupa.lua51 import LuaRuntime
    except ImportError:
        pass
    else:
        LuaRuntime().execute(code)
        return
    for name in ("lua5.1", "lua51", "luajit", "lua"):
        exe = shutil.which(name)
        if exe:
            probe = subprocess.run([exe, "-e", "print(_VERSION)"], capture_output=True, timeout=5)
            if probe.stdout.strip() != b"Lua 5.1":
                continue
            result = subprocess.run([exe, "-"], input=code, encoding="utf-8", capture_output=True, timeout=15)
            if result.returncode:
                raise AssertionError(result.stderr)
            return
    if os.name == "nt":
        root = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "bililive/livehime"
        for dll in sorted(root.glob("*/lua51.dll"), reverse=True):
            try:
                return run_dll(dll, code)
            except OSError:
                continue  # A different installation may match Python's architecture.
    raise unittest.SkipTest("requires Lua 5.1 (lupa.lua51, CLI or LUA51_DLL)")


class DuelStructureTests(unittest.TestCase):
    """Keep the scope and safety contracts visible even without a Lua runtime."""

    def test_hunt_scope_and_timing(self):
        code = DUEL.read_text(encoding="utf-8")
        gate = code.split("local function is_wigfrid_active_hunt", 1)[1].split("\nend", 1)[0]
        for check in ('"wathgrithr"', "a._jev_companion_slot", "slot.engine.owners",
                      "owners[a._jev_companion_owner]", 'r.active.op=="attack"',
                      "r.active.attack_target==t", "not r.guard_enemy"):
            self.assertIn(check, gate)
        step = code.split("function Duel.step", 1)[1]
        for check in ("is_wigfrid_active_hunt(a,t)", "hunt and c.target==nil",
                      '"open"', 's.mode=="strike" and cooldown<.6', "c.target==a and range>2.7",
                      "s.last_hit_at=G.GetTime()", ">=18", "Duel.clear(a)", "retreat(E,a,t,s,now)"):
            self.assertIn(check, step)

    def test_gear_scope(self):
        kit, safe = DUEL.read_text(encoding="utf-8").split("function Duel.safe", 1)
        for name in ("wathgrithr_improvedhat", "spear_wathgrithr_lightning", "wathgrithr_shield"):
            self.assertIn(name, kit)
            self.assertNotIn(name, safe)
        for check in ("c.weapon", "c.finiteuses:GetUses()>0", "c.armor.condition or 0)>0"):
            self.assertIn(check, kit)
        self.assertIn('ready(G.EQUIPSLOTS.HEAD,"wathgrithrhat")', safe)
        self.assertIn('ready(G.EQUIPSLOTS.HANDS,"spear_wathgrithr")', safe)


FIXTURE = r"""
local Duel=require("jev_tallbird_duel")
local now,hp,busy,cooling=0,1,false,false
local crowd,threats,events,bag={},{},{},{}
local pushes,stops,moves,clears=0,0,0,0
local queued,destination
local function bird(id)
    local c={cd=0,laststartattacktime=0,GetCooldown=function(self) return self.cd end}
    return {prefab="tallbird",GUID=id,x=3.2,components={combat=c},
        sg={HasStateTag=function(self,tag) return tag=="attack" and self.winding end}}
end
local t=bird(1)
local c=t.components.combat
local r={active={op="attack",attack_target=t}}
local function weapon(name,uses)
    return {prefab=name,components={weapon={},equippable={},
        finiteuses={GetUses=function() return uses or 1 end}}}
end
local function hat(name,condition)
    return {prefab=name,components={equippable={},armor={condition=condition or 1}}}
end
local inv={hands=weapon("spear_wathgrithr")}
function inv:GetEquippedItem(slot) return self[slot] end
function inv:FindItem(test)
    for _,item in ipairs(bag) do if test(item) then return item end end
end
local combat={InCooldown=function() return cooling end,
    SetTarget=function(self,target) self.target=target end}
local a={prefab="wathgrithr",x=0,_jev_companion_owner="owner",
    _jev_companion_slot={engine={owners={owner=r}}},
    sg={HasStateTag=function(_,tag) return tag=="busy" and busy end},
    components={combat=combat,inventory=inv,locomotor={}}}
local G={TheWorld={state={isday=true}},EQUIPSLOTS={HEAD="head",HANDS="hands"},
    TheSim={FindEntities=function() return crowd end},GetTime=function() return now end,
    ACTIONS={ATTACK="attack"},BufferedAction=function(actor,target,action)
        return {actor=actor,target=target,action=action}
    end}
function a.components.locomotor:PushAction(action,run)
    assert(run and action.actor==a and action.action==G.ACTIONS.ATTACK)
    assert(combat.target==action.target)
    pushes=pushes+1
    queued=action
end
function a:ClearBufferedAction() clears=clears+1;queued=nil end
function a:ListenForEvent(name,fn,source)
    assert(not events[name],"duplicate listener: "..name)
    events[name]={fn=fn,source=source or self}
end
function a:RemoveEventCallback(name,fn,source)
    local e=assert(events[name])
    assert(e.fn==fn and e.source==(source or self))
    events[name]=nil
end
local function emit(name,data)
    local e=assert(events[name])
    e.fn(e.source,data)
end
local E={position=function(o) return o.x,0 end,
    distance=function(actor,target) return math.abs(target.x-actor.x) end,
    dead=function() return false end,valid_point=function() return true end,
    health_ratio=function() return hp end,threats=function() return threats end,
    stop=function(actor) stops=stops+1;actor:ClearBufferedAction() end,
    move=function(_,x,z) moves=moves+1;destination={x=x,z=z} end}
local function step(time,target)
    now=time
    return Duel.step(G,E,a,target or t,now)
end
local function safe(guard) return Duel.safe(G,E,a,t,guard or false) end
local function state() return assert(a._jev_bird_duel) end
local function cleared()
    assert(not a._jev_bird_duel and not next(events) and not combat.target and not queued)
end
"""


class TallbirdDuelTests(unittest.TestCase):
    def lua(self, case):
        run_lua(FIXTURE + "\n" + case)

    def group(self, case):
        self.lua("""
        local watched={}
        local on,off=a.ListenForEvent,a.RemoveEventCallback
        function a:ListenForEvent(n,fn,src)
            if n~="newstate" then return on(self,n,fn,src) end
            assert(not watched[src]);watched[src]=fn
        end
        function a:RemoveEventCallback(n,fn,src)
            if n~="newstate" then return off(self,n,fn,src) end
            assert(watched[src]==fn);watched[src]=nil
        end
        local e,f,g=bird(2),bird(3),bird(4)
        for _,v in ipairs({t,e,f,g}) do
            v.components.health={IsDead=function() return false end}
        end
        e.x,f.x,g.x=6,8,9
        crowd={t,e}
        inv.head=hat("wathgrithrhat")
        a.components.hunger={IsStarving=function() return false end}
        local function poll(time)
            now=time
            local ok,why,group=safe()
            assert(ok,why)
            return Duel.step(G,E,a,t,time,group)
        end
        """ + case)

    def test_group_windups_independent_and_no_stale_listeners(self):
        self.group("""
        assert(poll(0) and pushes==1 and watched[t] and watched[e])
        e.x=3;e.components.combat.target=a;e.sg.winding=true
        watched[e](e)
        assert(not queued and destination.x<0 and moves==1)
        c.cd=1.2;c.target=a
        assert(poll(.3) and pushes==1)
        e.sg.winding=false;e.components.combat.cd=1.1
        crowd={t,e,f};threats={{guid=1},{guid=2}}
        assert(poll(.6) and pushes==2 and queued.target==t and watched[f])
        f.x=4;f.sg.winding=true;watched[f](f)
        assert(not queued and destination.x<0)
        crowd={t};threats={}
        assert(poll(.9) and not watched[e] and not watched[f])
        Duel.clear(a);assert(not next(watched));cleared()
        """)

    def test_group_hunt_needs_clear_exit_and_no_mixed_threat(self):
        self.group("""
        assert(safe() and not safe(true))
        hp=.45;assert(not safe());hp=1
        e.components.combat.target={};assert(not safe());e.components.combat.target=nil
        threats={{guid=33}};assert(not safe());threats={}
        crowd={t,e,f,g};assert(not safe());crowd={t,e}
        E.valid_point=function() return false end
        local ok,why=safe()
        assert(not ok and why=="bird_no_escape_point")
        E.valid_point=function() return true end
        assert(poll(0));local progress,reason=poll(18.1)
        assert(not progress and reason=="bird_no_hit_progress" and not next(watched))
        """)

    def test_guarded_nest(self):
        run_lua(f'dofile([[{(HERE / "guarded_nest.lua").as_posix()}]])')
        from executor.companion_tasks import _nearby_matches
        item = dict(prefab="tallbirdnest", product="tallbirdegg", guid=23,
                    kind="pick", can_take=True, nest_lure=dict(guard_guid=42))
        target = dict(type="inventory", prefab="tallbirdegg", allow_search=False)
        self.assertFalse(_nearby_matches(item, target))
        self.assertFalse(_nearby_matches(item, dict(target, pickup_guid=24)))
        self.assertTrue(_nearby_matches(item, dict(target, pickup_guid=23)))

    def test_hungry_hunter(self):
        run_lua(f'dofile([[{(HERE / "hungry_hunter.lua").as_posix()}]])')

    def test_open_survives_poll_and_retries_only_when_ready(self):
        self.lua("""
busy=true
assert(step(0) and pushes==0)
busy=false;cooling=true
assert(step(.1) and pushes==0)
cooling=false
assert(step(.2) and pushes==1 and queued.target==t and state().mode=="open")
for i=3,21 do assert(step(i/10) and pushes==1 and queued) end
assert(moves==0 and stops==0 and clears==0)
queued=nil -- swallowed action
assert(step(2.3) and pushes==2)
emit("onmissother",{target=t})
assert(state().spent and state().hits==0)
assert(step(2.4) and pushes==2 and not queued)
assert(step(4.4) and pushes==3)
cooling=true
assert(step(4.5) and state().mode=="wait" and not queued)
""")

    def test_opener_cooldown_waits_for_hit_or_attack_exit(self):
        for finish in ('emit("onhitother",{target=t,damage=20})', 'attacking=false'):
            with self.subTest(finish=finish):
                self.lua(f"""
local attacking=false
function a.sg:HasStateTag(tag) return tag=="attack" and attacking end
assert(step(0) and state().mode=="open")
attacking=true;cooling=true
assert(step(.1) and not state().spent and stops==0 and state().mode=="open" and queued)
{finish}
assert(step(.3) and stops==1 and state().mode=="wait" and not queued)
""")

    def test_long_approach_preserves_pending_opener(self):
        self.lua("""
t.x=18
assert(step(0) and pushes==1)
local first=queued
t.x=6
assert(step(2.1) and pushes==1 and queued==first)
t.x=3.2;c.target=a
assert(step(2.6) and state().mode=="bait" and not queued and moves==1)
""")

    def test_lost_aggro_one_recovery_and_separate_abort_reasons(self):
        self.lua("""
t.x=2.3
assert(step(0))
emit("onhitother",{target=t,damage=53})
assert(step(.1) and step(3.9) and pushes==1)
assert(step(4.1) and pushes==2)
emit("onhitother",{target=t,damage=53})
assert(step(4.2) and step(9) and pushes==2)
local ok,why=step(22.2)
assert(not ok and why=="bird_no_hit_progress")
t.sg.winding=true
E.valid_point=function() return false end
ok,why=step(23)
assert(not ok and why=="bird_no_escape_point")
""")

    def test_dropped_aggro_outside_melee_closes_once_then_waits_for_real_range(self):
        self.lua("""
assert(step(0))
emit("onhitother",{target=t,damage=53})
t.x=5
assert(step(.1) and step(4.1) and step(4.2) and moves==1 and pushes==1)
assert(destination.x==2.5)
a.x=2.5
assert(step(4.6) and pushes==2 and state().reopened)
""")

    def test_successful_opener_is_not_requeued(self):
        self.lua("""
assert(step(0) and queued)
emit("onhitother",{target=t,damage=20})
assert(step(.1) and state().spent and not queued)
assert(step(3) and pushes==1 and state().mode=="wait")
""")

    def test_idle_bird_after_first_hit_changes_angle_but_respects_windup(self):
        self.lua("""
t.x=2.4
assert(step(0))
emit("onhitother",{target=t,damage=53})
c.target=a
assert(step(.1) and step(.8) and moves==0)
E.valid_point=function(_,x,z) return z>=0 end
assert(step(1.5) and destination.z>0 and moves==1)
assert(step(1.6) and state().mode=="reangle")
t.sg.winding=true
emit("newstate")
assert(state().mode=="out" and moves==2)
t.sg.winding=false
local ok,why=step(18.5)
assert(not ok and why=="bird_no_hit_progress")
""")

    def test_recover_lost_counter_once_without_replacing_queued_strike(self):
        self.lua("""
function a:GetBufferedAction() return queued end
c.target=a;c.cd=1.6
assert(step(0) and step(.3) and pushes==1)
queued=nil
assert(step(.4) and pushes==2)
queued=nil
assert(step(.7) and pushes==2)
emit("onhitother",{target=t,damage=53})
assert(step(.8) and state().mode=="out" and pushes==2)
""")

    def test_self_target_baits_inside_attack_range(self):
        self.lua("""
c.target=a
assert(step(0) and moves==1 and destination.x==t.x and state().mode=="bait")
assert(step(.1) and moves==1)
t.x=2.7
assert(step(.3) and state().mode=="wait" and stops==1 and pushes==0)
""")

    def test_other_target_waits_and_cancels_pending_opener(self):
        self.lua("""
c.target={}
assert(step(0) and step(.5) and state().mode=="wait")
assert(pushes==0 and not combat.target and moves==0 and stops==1)
c.target=nil
assert(step(1) and queued)
c.target={};t.x=4
assert(step(1.1) and not queued and not combat.target and moves==0)
""")

    def test_other_target_preempts_counter_and_approach(self):
        for cd, distance in ((1, 3), (0, 6)):
            with self.subTest(cd=cd, distance=distance):
                self.lua(f"""
c.target={{}};c.cd={cd};t.x={distance}
assert(step(0) and pushes==0 and queued==nil and moves==0)
assert(state().mode=="wait" and stops==1 and not combat.target)
""")

    def test_other_target_cancels_opener_and_strike_during_cooldown(self):
        for mode, cd in (("open", 0), ("strike", 1)):
            with self.subTest(mode=mode):
                self.lua(f"""
c.cd={cd}
assert(step(0) and state().mode=="{mode}" and queued and combat.target==t)
c.target={{}};c.cd=1
assert(step(.1) and pushes==1 and queued==nil and not combat.target)
assert(state().mode=="wait" and stops==1 and moves==0)
""")

    def test_other_target_clears_late_attack_while_waiting(self):
        self.lua("""
c.target={}
assert(step(0) and state().mode=="wait")
function a:GetBufferedAction() return queued end
queued=G.BufferedAction(a,t,G.ACTIONS.ATTACK)
combat.target=t
assert(step(.1) and not queued and not combat.target and stops==1)
local other=bird(2)
combat.target=other
function a.sg:HasStateTag(tag) return tag=="moving" end
assert(step(.2) and stops==2 and combat.target==other)
""")

    def test_first_probe_waits_for_other_target_without_starting_hunt(self):
        for cd, distance in ((1, 3), (0, 6)):
            with self.subTest(cd=cd, distance=distance):
                self.lua(f"""
r.active=nil
c.target={{}};c.cd={cd};t.x={distance}
assert(safe() and step(0) and pushes==0 and not queued and moves==0)
assert(state().mode=="wait" and not state().started)
r.active={{op="attack",attack_target=t}}
assert(step(.1) and state().started==.1 and pushes==0 and moves==0)
""")

    def test_other_target_still_dodges_close_peck(self):
        self.lua("""
c.target={};c.cd=1;t.x=4.4;t.sg.winding=true
assert(step(0) and state().mode=="out" and moves==1 and destination.x<0)
t.x=4.5
assert(step(.1) and state().mode=="wait" and moves==1 and pushes==0)
""")

    def test_waiting_for_other_target_does_not_extend_hunt_timeout(self):
        self.lua("""
c.target={};c.cd=1
assert(step(0) and step(17.9) and state().last_hit_at==0)
assert(not step(18) and pushes==0 and moves==0)
cleared()
""")

    def test_windup_event_and_poll_dodge_then_counter_once(self):
        self.lua("""
assert(step(0) and queued and events.newstate.source==t)
t.sg.winding=true
emit("newstate")
assert(state().mode=="out" and destination.x<0 and not queued and moves==1)
assert(step(.1) and moves==1)
assert(step(.3) and moves==2 and destination.x<0)
t.sg.winding=false;c.target=a;c.cd=1;c.laststartattacktime=.3
assert(step(.5) and state().mode=="strike" and pushes==2)
assert(step(.6) and pushes==2)
c.cd=.5
assert(step(.7) and state().mode=="out" and moves==3 and not queued)
""")

    def test_winding_poll_checks_escape_path_before_moving(self):
        self.lua("""
assert(step(0))
t.sg.winding=true
E.valid_point=function() return false end
assert(not step(.1) and moves==0)
E.valid_point=function() return true end
assert(step(.2) and moves==1 and destination.x<0 and not queued)
""")

    def test_timeout_ignores_miss_zero_damage_and_unrelated_hit(self):
        self.lua("""
assert(step(5) and state().started==5 and state().last_hit_at==5)
assert(step(22.9))
emit("onhitother",{target=bird(2),damage=20})
emit("onhitother",{target=t,damageresolved=0,damage=10})
emit("onmissother",{target=t})
assert(state().last_hit_at==5 and state().hits==0)
assert(not step(23))
cleared()
""")

    def test_real_hit_resets_timeout_and_motion_defers_abort(self):
        self.lua("""
assert(step(0))
now=17
emit("onhitother",{target=t,damageresolved=20})
assert(state().hits==1 and state().spent and state().last_hit_at==17)
c.target=a;t.x=5
assert(step(18) and not queued and step(34.9))
t.x=4
assert(step(35) and state().mode=="bait")
assert(not step(35.1))
cleared()
""")

    def test_windup_at_timeout_still_dodges(self):
        self.lua("""
assert(step(0) and queued)
t.sg.winding=true
assert(step(18) and state().mode=="out" and moves==1 and not queued)
assert(step(18.1) and moves==1)
assert(not step(18.3))
cleared()
""")

    def test_dodge_progress_and_stalled_escape(self):
        self.lua("""
c.target=a
assert(step(0))
t.sg.winding=true
now=17.9
emit("newstate")
t.x=4
assert(step(18) and state().mode=="out")
assert(not step(18.2))
cleared()
""")

    def test_target_change_clear_and_stale_callbacks(self):
        self.lua("""
assert(step(0) and queued)
local old=state()
local other=bird(2)
r.active.attack_target=other
assert(step(10,other) and queued.target==other and state()~=old)
assert(state().started==10 and events.newstate.source==other and clears==1)
t.sg.winding=true
old.onwindup()
old.onhit(a,{target=t,damage=10})
assert(moves==0 and state().hits==0 and old.hits==0)
Duel.clear(a)
Duel.clear(a)
cleared()
assert(step(40,other) and state().started==40 and pushes==3)
""")

    @staticmethod
    def legacy_cases():
        return {
            "wendy": """a.prefab="wendy"
                a.components.ghostlybond={summoned=true,ghost={IsValid=function() return true end,components={}}}""",
            "wickerbottom": 'a.prefab="wickerbottom"',
            "other": 'a.prefab="wilson"',
            "guard": "r.guard_enemy=t",
            "guard_without_active": "r.active=nil;r.guard_enemy=t",
            "different_op": 'r.active.op="follow"',
            "different_target": "r.active.attack_target=bird(2)",
            "missing_slot": "a._jev_companion_slot=nil",
            "missing_engine": "a._jev_companion_slot.engine=nil",
            "different_owner": 'a._jev_companion_owner="stranger"',
        }

    def test_scope_exclusions_keep_old_wait_and_counter(self):
        cases = self.legacy_cases()
        cases["inactive"] = "r.active=nil"
        for label, setup in cases.items():
            with self.subTest(label=label):
                self.lua(setup + """
assert(safe())
assert(step(0) and state().mode=="wait" and stops==1)
c.target=a
assert(step(20) and state().mode=="wait" and not state().started)
assert(moves==0 and pushes==0 and not combat.target)
c.cd=1
assert(step(21) and pushes==1 and state().mode=="strike")
""")

    def test_other_target_keeps_legacy_counter_and_approach_outside_hunt(self):
        for label, setup in self.legacy_cases().items():
            with self.subTest(label=label):
                self.lua(setup + """
c.target={};c.cd=1;t.x=3
assert(step(0) and pushes==1 and queued.target==t and state().mode=="strike")
""")
                self.lua(setup + """
c.target={};c.cd=0;t.x=6
assert(step(0) and moves==1 and destination.x==t.x and state().mode=="bait")
""")

    def test_first_probe_does_not_cache_inactive_role(self):
        self.lua("""
r.active.attack_target=nil
assert(step(0) and state().mode=="wait" and not state().started)
r.active.attack_target=t
assert(step(.1) and state().mode=="open" and state().started==.1)
""")

    def test_spears_shield_and_bat_requirements(self):
        self.lua("""
for _,name in ipairs({"spear_wathgrithr","spear_wathgrithr_lightning"}) do
    inv.head=nil;inv.hands=weapon(name)
    assert(safe())
    inv.head=hat("wathgrithr_improvedhat")
    assert(safe())
    inv.hands=weapon(name,0)
    assert(not safe())
    inv.hands=weapon(name);inv.hands.components.weapon=nil
    assert(not safe())
end
local bat={prefab="hambat",components={equippable={},perishable={GetPercent=function() return .7 end}}}
for _,hand in ipairs({weapon("wathgrithr_shield"),bat}) do
    inv.hands=hand;inv.head=nil
    assert(not safe())
    inv.head=hat("footballhat")
    assert(not safe())
    for _,name in ipairs({"wathgrithrhat","wathgrithr_improvedhat"}) do
        inv.head=hat(name)
        assert(safe())
        inv.head=hat(name,0)
        assert(not safe())
        inv.head=hat(name);inv.head.components.equippable=nil
        assert(not safe())
    end
end
inv.head=hat("wathgrithrhat")
bat.components.perishable.GetPercent=function() return .69 end
assert(not safe())
inv.hands=weapon("wathgrithr_shield",0)
assert(not safe())
inv.hands=weapon("wathgrithr_shield");inv.hands.components.weapon=nil
assert(not safe())
inv.hands=weapon("wathgrithr_shield");inv.hands.components.armor={condition=0}
assert(not safe())
inv.hands={prefab="wathgrithr_shield"}
assert(not safe())
""")

    def test_guard_keeps_original_equipment_and_inventory_fallback(self):
        self.lua("""
r.guard_enemy=t
inv.head=hat("wathgrithr_improvedhat")
assert(not safe(true))
inv.head=hat("wathgrithrhat")
assert(safe(true))
for _,name in ipairs({"spear_wathgrithr_lightning","wathgrithr_shield"}) do
    inv.hands=weapon(name)
    assert(not safe(true))
end
inv.hands={prefab="hambat",components={equippable={},perishable={GetPercent=function() return 1 end}}}
assert(safe(true))
inv.head=nil
assert(not safe(true))
inv.hands=nil
bag={weapon("spear_wathgrithr"),hat("wathgrithrhat")}
assert(safe(true) and not safe())
a.components.hunger={IsStarving=function() return true end}
assert(not safe(true))
""")

    def test_health_night_and_nearby_threats(self):
        self.lua("""
assert(safe())
hp=.24
assert(not safe())
hp=.25
assert(safe())
hp=1;G.TheWorld.state.isnight=true
assert(not safe())
G.TheWorld.state.isnight=false;G.TheWorld.state.isday=false
assert(not safe())
inv.head=hat("wathgrithrhat")
assert(safe())
G.TheWorld.state.isday=true
crowd={t,bird(2)}
assert(not safe())
crowd={t,{components={},HasTag=function(_,tag) return tag=="hostile" end}}
assert(not safe())
crowd={t}
threats={{guid=t.GUID},{guid=3}}
assert(not safe())
threats={{guid=t.GUID}}
assert(safe())
""")


if __name__ == "__main__":
    unittest.main()
