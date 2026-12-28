import tempfile
from pathlib import Path
import unittest

from executor.companion_search import ResourceSearch
from executor.team_runner import wear_pack
from executor.world_graph import WorldGraph
from mcp_agent.companion_planner import slim_planning_context

try:
    from lupa.lua51 import LuaRuntime
except ImportError:
    LuaRuntime = None


class SharedGarden(unittest.TestCase):
    def setUp(self):
        self.world = dict(world_id="duo_garden", season="autumn", day=2, time=.25, phase="day")
        self.plant = dict(guid=22, prefab="berrybush_juicy", x=32,z=0,status="growing",days=.5,cycles=3)
        self.sight = dict(world=self.world, buddy_id="buddy1", version=1, buddy=dict(position=dict(x=32,z=0)),
                          perception=dict(cell_size=4, growth=[self.plant], growth_radius=15,
                                          cells=[dict(gx=i,gz=0,land=True) for i in range(9)],
                                          map_edge=[dict(gx=9,gz=0,land=False)]))
        self.peer = dict(world=self.world, buddy_id="buddy2", version=1, buddy=dict(position=dict(x=0,z=0)),
                         perception=dict(cell_size=4,points=[dict(id="4:0",x=16,z=0)]))
        self.graph = WorldGraph()
        self.w = ResourceSearch(graph=self.graph)
        self.k = ResourceSearch(graph=self.graph)

    def test_share_recheck_never_authorize_pick_or_wait(self):
        self.w.observe(self.sight)
        self.k.observe(self.peer)
        self.assertFalse(self.graph.cells[9,0]["land"])
        info=self.k.summary()["plant_revisits"][0]
        self.assertEqual((info["est_days_left"],info["cycles_left"]),(.5,3))
        self.assertIsNone(self.k.select_known("berries_juicy",self.peer))
        self.world["time"]=.76
        self.assertEqual(self.k.select_known("berries_juicy",self.peer)["x"],16)
        self.assertEqual(self.k.summary()["plant_revisits"][0]["status"],"recheck")
        self.assertFalse(self.k.summary()["sources"])
        self.sight["perception"]["growth"]=[]
        self.w.observe(self.sight)
        self.assertFalse(self.k.summary()["plant_revisits"])

    def test_snapshot_excludes_raw_buffers(self):
        context=dict(members={"buddy1":dict(observation=self.sight)},request_ids=["buddy1"])
        obs=slim_planning_context(context)["members"]["buddy1"]["observation"]
        self.assertFalse({"growth","growth_radius","map_edge"} & obs["perception"].keys())

    def test_winter_fertilizer_and_rollback(self):
        self.w.observe(self.sight)
        self.world.update(day=3,season="winter")
        self.k.observe(self.peer)
        self.assertEqual(self.k.summary()["plant_revisits"][0]["status"],"paused")
        self.assertIsNone(self.k.select_known("berries_juicy",self.peer))
        self.world.update(day=4,season="spring")
        self.plant.update(status="barren",cycles=0)
        self.w.observe(self.sight)
        self.assertEqual(self.k.summary()["plant_revisits"][0]["status"],"barren")
        self.world.update(day=2)
        self.k.observe(self.peer)
        self.assertEqual(self.k.summary()["plant_revisits"],[])

    def test_save_and_reopen_in_same_world_only(self):
        with tempfile.TemporaryDirectory() as root:
            self.graph.persist_root=Path(root)
            self.w.observe(self.sight)
            self.graph.save(force=True)
            other=ResourceSearch(graph=WorldGraph(persist_root=Path(root)))
            other.observe(self.peer)
            self.assertEqual(other.summary()["plant_revisits"][0]["est_days_left"],.5)
            self.world["world_id"]="another_world"
            other.observe(self.peer)
            self.assertFalse(other.summary()["plant_revisits"])

    def test_put_on_owned_pack_in_safe_idle_slot(self):
        coat=dict(guid=1,slot="body",prefab="armorwood",equipped=True,can_unequip=True)
        pack=dict(guid=2,slot="body",prefab="backpack",usable=True)
        o=dict(self.peer,bound=True,equipment=[coat,pack],capabilities=["unequip","equip"],
               buddy=dict(health=100,hunger=90,hunger_max=150))
        self.assertFalse(wear_pack(dict(o,escape=True),{}))
        self.assertFalse(wear_pack(o,{"tasks":[dict(target=dict(type="attack"))]}))
        self.assertEqual(wear_pack(o,{}),("unequip",{"item_guid":1}))
        coat["equipped"]=False
        self.assertEqual(wear_pack(o,{}),("equip",{"item_guid":2}))
        pack["equipped"]=True
        self.assertFalse(wear_pack(o,{}))

    @unittest.skipIf(LuaRuntime is None,"requires Lua 5.1")
    def test_resource_radius(self):
        LuaRuntime(unpack_returned_tuples=True).execute("dofile('tests/regression/resource_radius.lua')")

    @unittest.skipIf(LuaRuntime is None,"requires Lua 5.1")
    def test_bee_escape(self):
        LuaRuntime(unpack_returned_tuples=True).execute("dofile('tests/regression/bee_escape.lua')")

    @unittest.skipIf(LuaRuntime is None,"requires Lua 5.1")
    def test_escape_burning_drops(self):
        LuaRuntime(unpack_returned_tuples=True).execute("dofile('tests/regression/fire_contact.lua')")

    @unittest.skipIf(LuaRuntime is None,"requires Lua 5.1")
    def test_local_clock_and_shared_mask(self):
        lua=LuaRuntime(unpack_returned_tuples=True)
        lua.execute("""
        local M=dofile("Fern-DST/mods/team_capabilities/scripts/jev_companion_perception.lua")
        local function yes() return true end
        local function no() return false end
        local G={TUNING={TOTAL_DAY_TIME=480},TheWorld={Map={IsPassableAtPoint=yes,IsAboveGroundAtPoint=yes},
                Pathfinder={IsClear=yes}}}
        local E={now=function() return 120 end, position=function(a) return 0,0 end}
        local a={components={locomotor={}}}
        local player={player_classified={MapExplorer={}},CanSeePointOnMiniMap=function(self,x,y,z)
            return x==20 and z==0 end}
        local p={IsBarren=no,CanBePicked=no,cycles_left=2,targettime=360}
        local bush={GUID=72,IsValid=yes,HasTag=no,prefab="berrybush",components={pickable=p}}
        local pond={GUID=75,IsValid=yes,HasTag=no,prefab="pond",components={childspawner={
            childname="frog",childreninside=2,numchildrenoutside=0,spawning=true,timetonextspawn=18}}}
        local P=M.new(G,E)
        local r=P.observe(a,{bush,pond},player)
        assert(#r.map_edge==1 and r.map_edge[1].gx==5)
        assert(r.pois[1].spawn_seconds==18 and r.pois[1].frogs_out==0)
        assert(r.growth[1].days==.5 and r.growth[1].cycles==2)
        p.paused=true
        assert(P.observe(a,{bush},player).growth[1].status=="paused")
        p.paused=false;p.useexternaltimer=true;p.getregentimertime=function() return 480 end
        assert(P.observe(a,{bush},player).growth[1].days==1)
        p.IsBarren=yes
        assert(P.observe(a,{bush},player).growth[1].status=="barren")
        """)
