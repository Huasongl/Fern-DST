package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local function yes() return true end
local function no() return false end
local G={GetTime=function() return 120 end, Ents={}, ACTIONS={MINE={}},
    TUNING={TOTAL_DAY_TIME=480},TheSim={},TheWorld={Map={IsPassableAtPoint=yes,IsAboveGroundAtPoint=yes},
    Pathfinder={IsClear=yes}},pcall=function() return true,string.rep("a",64) end}
local function entity(id,prefab,x,components)
    local e={GUID=id,prefab=prefab,IsValid=yes,HasTag=no,components=components,
        Transform={GetWorldPosition=function() return x,0,0 end}}
    G.Ents[id]=e
    return e
end
local actor=entity(1,"wigfrid",0,{inventory={CanAcceptCount=function() return 1 end},locomotor={}})
function actor:GetDistanceSqToInst(e) return (e.Transform:GetWorldPosition())^2 end
for _,limit in ipairs({10,15,20,25}) do
    local radius=math.min(limit,20)
    local E=require("jev_companion_world").new(G,nil,nil,nil,nil,{scan_radius=limit})
    local A=require("jev_companion_actions").new(G,E)
    local P=require("jev_companion_perception").new(G,E)
    for _,x in ipairs({15,18,20,20.1}) do
        local item=entity(2,"goldnugget",x,{inventoryitem={canbepickedup=true,IsHeld=no}})
        local rock=entity(3,"rock2",x,{workable={CanBeWorked=yes,GetWorkLeft=function() return 2 end,
            GetWorkAction=function() return G.ACTIONS.MINE end}})
        local bush=entity(4,"berrybush",x,{pickable={IsBarren=no,CanBePicked=no,cycles_left=2,targettime=360}})
        function G.TheSim:FindEntities(_,_,_,r) assert(r==radius);return {item} end
        assert((E.collect_target(actor,item.GUID)~=nil)==(x<=radius))
        assert((A.work_target(actor,rock.GUID)~=nil)==(x<=radius))
        assert((E.search_found(actor,{"goldnugget"})==true)==(x<=radius))
        assert(not E.search_found(actor,{"goldnugget"},{[item.GUID]=true}))
        local seen=P.observe(actor,{bush})
        assert(seen.resource_radius==radius and seen.growth_radius==radius)
        assert((#seen.growth==1)==(x<=radius))
    end
end

-- Re-evaluate the same birch when its guaranteed loot changes, including winter.
do
    G.ACTIONS.CHOP={}
    local E=require("jev_companion_world").new(G,nil,nil,nil,nil,{scan_radius=20})
    local A=require("jev_companion_actions").new(G,E)
    local c={growable={stage=2},workable={CanBeWorked=yes,GetWorkLeft=function() return 6 end,
        GetWorkAction=function() return G.ACTIONS.CHOP end}}
    local tree=entity(86,"deciduoustree",5,c)
    local function yields(want)
        assert(table.concat(A.work_target(actor,tree.GUID).products,",")==want)
    end
    yields("log")
    c.lootdropper={loot={"log","log"}}
    yields("log")
    c.growable.stage=3
    c.lootdropper.loot={"log","log","log","acorn"}
    yields("log,acorn")
    c.lootdropper.loot={"log","log","log"}
    yields("log")
    tree.HasTag=function(_,tag) return tag=="burnt" end
    yields("charcoal")
end

-- Clustered wild heads may be selected individually in daylight, far from home.
local E=require("jev_companion_world").new(G,nil,nil,nil,nil,{scan_radius=20})
local P=require("jev_companion_perception").new(G,E)
local blue=entity(16,"blue_mushroom",7,{pickable={canbepicked=true,caninteractwith=false,CanBePicked=yes}})
local function cap()
    local row=P.observe(actor,{blue}).pois[1]
    assert(row and row.open_phase=="night")
    return row
end
assert(not cap().harvestable and not cap().depleted)
blue.components.pickable.caninteractwith=true
assert(cap().harvestable)
blue.components.pickable.canbepicked=false
blue.components.pickable.CanBePicked=no
assert(cap().depleted and not cap().harvestable)
-- At distance 2.25 the old server reported success for a 2-unit goal.
assert(E.arrived(actor,2.25,0,{}))
assert(not E.arrived(actor,2.25,0,{arrival_radius=2}))
assert(E.arrived(actor,2,0,{arrival_radius=2}))
assert(not E.arrived(actor,2,0,{web_probe=true}))
E.is_host_manager=yes
local A=require("jev_companion_actions").new(G,E)
G.AllPlayers={actor}
G.ACTIONS.HAMMER={}
G.TheWorld.state={isday=true}
actor._jev_companion_places={home={x=100,z=0}}
local head=entity(5,"pighead",4,{workable={CanBeWorked=yes,GetWorkLeft=function() return 2 end,
    GetWorkAction=function() return G.ACTIONS.HAMMER end}})
local peer=entity(6,"pighead",8,{})
function peer:HasTag(t) return t=="structure" or t==self.extra end
function G.TheSim:FindEntities() return {head,peer} end
assert(A.work_target(actor,5).work=="HAMMER")
actor.userid="host"
local companion={_jev_companion_slot={id="buddy2"},_jev_companion_owner="host",_jev_companion_created_for="host"}
G.AllPlayers={companion,actor}
assert(A.work_target(actor,5).work=="HAMMER")
companion.userid="guest"
assert(not A.work_target(actor,5))
companion.userid=nil
companion._jev_companion_owner="other"
assert(not A.work_target(actor,5))
companion._jev_companion_owner="host"
G.AllPlayers={companion}
assert(not A.work_target(actor,5))
G.AllPlayers={actor,companion}
peer._jev_player_house=true
assert(not A.work_target(actor,5))
peer._jev_player_house=nil
peer.extra="hostile"
assert(not A.work_target(actor,5))
peer.extra=nil
peer.prefab="treasurechest"
assert(not A.work_target(actor,5))
peer.prefab="pighead"
head.prefab="pighouse"
assert(not A.work_target(actor,5))
head.prefab="pighead"
G.TheWorld.state.isday=false
assert(not A.work_target(actor,5))
