package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local function yes() return true end
local function no() return false end
local scene={}
local G={GetTime=function() return 11 end,TheSim={FindEntities=function() return scene end},
    TheWorld={state={isday=true},Map={IsPassableAtPoint=yes,IsAboveGroundAtPoint=yes},Pathfinder={IsClear=yes}}}
local E=require("jev_companion_world").new(G)
local P=require("jev_companion_perception").new(G,E)
local function entity(id,name,x,z)
    return {GUID=id,prefab=name,IsValid=yes,HasTag=no,components={combat={},health={IsDead=no}},
        Transform={GetWorldPosition=function() return x,0,z end}}
end
local a=entity(1,"wickerbottom",0,0)
a.components.locomotor={}
local function move(x,z)
    return P.point(a,{point_id=(x/4)..":"..(z/4),x=x,z=z})
end
scene={entity(2,"pond",15,0)}
assert(move(16,0),"single pond")
scene[2]=entity(3,"pond",15,5)
scene[3]=entity(4,"pond",16,-4)
assert(move(16,0).pond_risk and not move(-16,0).pond_risk and P.observe(a,scene).pond_risk)
assert(#E.threats(a,{})==0, 'a pond by itself never triggers flight')
G.TheWorld.state.iswinter=true
assert(not move(16,0).pond_risk)
G.TheWorld.state.iswinter=false
scene[4]=entity(5,"frog",-2,0)
scene[4].components.combat.target=a
local out=P.escape_point(a,E.threats(a,{}),scene,{})
assert(out and out.x<8,"avoid escaping straight into next pond")
scene={entity(6,"frog",8,0),entity(7,"frog",9,4),entity(8,"frog",9,-4)}
assert(move(16,0).pond_risk and not move(-16,0).pond_risk,"check midpoint before aggro")
scene={entity(9,"frog",5,0),entity(10,"frog",-3,4),entity(11,"frog",-3,-4)}
for _,e in ipairs(scene) do e.components.combat.target=a end
local threats=E.threats(a,{})
local gap=P.escape_point(a,threats,scene,{})
assert(gap and gap.heading and gap.x^2+gap.z^2>=12^2,"exit enclosure")
assert(P.escape_point(a,threats,scene,{}).id==gap.id)
G.TheWorld.Pathfinder.IsClear=no
assert(not P.escape_point(a,threats,scene,{}),"no exit through obstacles")
