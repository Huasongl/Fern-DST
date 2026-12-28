package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local function yes() return true end
local function no() return false end
local scene={}
local G={GetTime=function() return 10 end,TheSim={FindEntities=function() return scene end},
    TheWorld={Map={IsPassableAtPoint=yes,IsAboveGroundAtPoint=yes},Pathfinder={IsClear=yes}}}
local E=require("jev_companion_world").new(G)
local function entity(id,name,x,z)
    return {GUID=id,prefab=name,IsValid=yes,HasTag=no,components={combat={},health={IsDead=no}},
        Transform={GetWorldPosition=function() return x,0,z end}}
end
local a=entity(1,"wendy",0,0)
a.components.locomotor={}
local tree=entity(2,"leif",14,0)
tree.HasTag=function(_,t) return t=="epic" end
scene={tree}
assert(#E.threats(a,{})==0,"neutral treeguard at shore must not lock the actor")
tree.components.combat.target=a
local threats=E.threats(a,{})
assert(#threats==1 and threats[1].targeting_buddy)
-- Thin diagonal path between the usual 4-unit samples.
G.TheWorld.Map.IsPassableAtPoint=function(_,x,_,z)
    return x<=0 and math.abs(z+x*math.tan(math.pi/8))<0.10
end
local p=E.escape_point(a,threats,{})
assert(p and p.x<0 and p.z>0 and p.id:match("^shore:"),"safe shore bearing")
G.TheWorld.Pathfinder.IsClear=no
assert(not E.escape_point(a,threats,{}),"never cut through a blocked path")
G.TheWorld.Pathfinder.IsClear=yes
local fire=entity(3,"campfire",-3,1.25)
fire.HasTag=function(_,tag) return tag=="fire" end
scene={tree,fire}
assert(not E.escape_point(a,threats,{}),"never cross a fire to leave shore")

local M=require("jev_camp_memory")
M.lit(a,42,20,0,10)
local old=M.report(a,{}, {},0,13,0,0)
assert(not old.sites[1].visible and old.carried==0)
local view=M.report(a,{trees={{guid=42,x=20,z=0,status="burnt"}}},{},0,14,18,0)
assert(view.sites[1].visible and view.sites[1].status=="burnt" and view.carried==0)
local ground=M.report(a,{},{ {guid=55,x=20,z=0,kind="pickup",product="charcoal",can_take=false} },0,16,18,0)
assert(#ground.sites==0 and #ground.ground==1 and ground.carried==0)
assert(M.report(a,{},{},1,17,18,0).carried==1)
assert(not M.report({}, {},{},0,17,18,0))
M.lit(a,43,20,0,20)
assert(not M.report(a,{},{},0,5,0,0),"do not reuse a future site")

-- A live, managed solo Wendy may use the same inspected plot as other farmers.
-- Supplying a role name or a stale plot ID cannot authorize the action.
local crop=entity(51,"farm_plant_carrot",2,0)
crop.HasTag=function(_,tag) return tag=="farm_plant" end
crop.plant_def={product="carrot"}
crop.components.growable={GetCurrentStageData=function() return {name="full"} end}
crop.components.pickable={CanBePicked=yes,IsStuck=no}
local bin=entity(52,"treasurechest",4,0)
bin.components.container={}
bin._jev_solo_owner="host"
local foreign=entity(53,"treasurechest",3,0)
foreign.components.container={}
foreign._jev_solo_owner="elsewhere"
scene={crop,bin,foreign}
G.Ents={[51]=crop,[52]=bin,[53]=foreign}
G.EQUIPSLOTS={HANDS=1}
G.WORLD_TILES={FARMING_SOIL=7}
G.TheWorld.state={isday=true}
G.TheWorld.components={}
G.TheWorld.Map.GetTileCenterPoint=function() return 0,0,0 end
G.TheWorld.Map.GetTileAtPoint=function() return 7 end
G.ACTIONS={PICK="pick"}
G.BufferedAction=function(_,e,op) return {target=e,op=op} end
a.userid="host"
a._jev_companion_owner=a.userid
a._jev_companion_places={home={x=0,z=0,anchor_id="home"},rows={home={guid=52}}}
a._jev_companion_slot={id="buddy1",host_manager=true,solo_host=yes}
a.components.inventory={FindItems=function() return {} end,GetEquippedItem=function() end}
local env={position=E.position,distance=function(_,e) local x,z=E.position(e);return math.sqrt(x*x+z*z) end,dead=no,is_host_manager=yes,
    count=function() return 0 end,valid_point=yes}
local farm=require("jev_home_farm").new(G,env,function(_,_,action)
    return action.op=="pick" and action.target==crop
end)
local report=farm.scan(a,scene)
assert(report.options[1].id=="pick_51")
assert(report.solo_storage and #report.supplies_bins==1 and report.supplies_bins[1]==52)
assert(farm.run(a,{args={plot_id="pick_51"}}))
assert(not farm.run(a,{args={plot_id="pick_54"}}))
a._jev_companion_slot.solo_host=no
assert(not farm.scan(a,scene))
a._jev_companion_slot.solo_host=yes
a._jev_companion_owner="someone_else"
assert(not farm.scan(a,scene))
