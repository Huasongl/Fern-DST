package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local function yes() return true end
local function no() return false end
local now,count,cd,attacking,clear=10,0,0,false,true
local G={GetTime=function() return now end,TheWorld={state={isday=true},
    Map={IsPassableAtPoint=yes,IsAboveGroundAtPoint=yes},Pathfinder={IsClear=function() return clear end}}}
local function entity(id,name,x)
    return {GUID=id,prefab=name,x=x,IsValid=yes,HasTag=no,components={},
        Transform={GetWorldPosition=function() return x,0,0 end}}
end
local a=entity(1,"wendy",0)
a.components={locomotor={},health={currenthealth=150,GetPercent=function() return 1 end},
    hunger={current=26},inventory={CanAcceptCount=function() return 1 end}}
function a:GetDistanceSqToInst(other) return (self.x-other.x)^2 end
local loot=entity(2,"monstermeat",-.4)
loot.components.inventoryitem={canbepickedup=true,IsHeld=no}
local arm=entity(3,"tentacle",5.5)
arm.components.combat={GetCooldown=function() return cd end}
arm.sg={HasStateTag=function(_,tag) return tag=="attack" and attacking end}
G.Ents={[2]=loot,[3]=arm}
local world=require("jev_companion_world").new(G)
local h={prefab="tentacle",x=5.5,z=0,guid=3}
local threats={h}
local function request()
    return {op="collect",args={target_guid=2},product="monstermeat",before=0,started=now}
end
local function exit() return {x=-8,z=0,id="away"} end
world.escape_point=exit
local function allowed(q) return world.tentacle_pickup(a,q or request(),threats,now) end
for _,name in ipairs({"wickerbottom","wendy","wathgrithr","wilson"}) do
    a.prefab=name
    assert(allowed())
end
local q=request()
q.args.follow_guids={5}
assert(not allowed(q))
assert(not allowed({op="work"}))
clear=false;assert(not allowed());clear=true
world.escape_point=function() return nil end
assert(not allowed());world.escape_point=exit
threats[2]=h;assert(not allowed());threats[2]=nil
G.TheWorld.state.isnight=true;assert(not allowed());G.TheWorld.state.isnight=false
a.components.health.currenthealth=55;assert(not allowed());a.components.health.currenthealth=150
h.x=3.9;h.targeting_buddy=true;assert(not allowed())
cd=1.35;attacking=true;assert(not allowed())
attacking=false;q=request();assert(allowed(q))
now=10.4;assert(not allowed(q))
cd=.45;assert(not allowed())
cd=1.25
local moved=false
local server=require("jev_companion_server").new({
    now=G.GetTime,dead=no,position=world.position,threats=function() return threats end,
    tentacle_pickup=world.tentacle_pickup, count=function() return count end,
    escape_point=exit,stop=function() end,snapshot=function() return {} end,reply=no,
    move=function() moved=true;return true end})
local r={buddy=a,player={IsValid=yes},last_seen=now,active=request()}
server.owners.player=r
server:tick()
assert(r.active and not r.escape)
now=now+.1;count=1;G.Ents[2]=nil
server:tick()
assert(not r.active and r.last_action_result.status=="completed" and r.escape and moved)
