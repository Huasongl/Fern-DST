package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local function yes() return true end
local function no() return false end
local scene,now={},10
local G={GetTime=function() return now end,TheSim={FindEntities=function() return scene end},
    TheWorld={state={isday=true},Map={IsPassableAtPoint=yes,IsAboveGroundAtPoint=yes},Pathfinder={IsClear=yes}}}
local E=require("jev_companion_world").new(G)
local function entity(id,name,x,z)
    return {GUID=id,prefab=name,IsValid=yes,HasTag=no,components={combat={},health={IsDead=no}},
        Transform={GetWorldPosition=function() return x,0,z end}}
end
local a=entity(1,"wickerbottom",0,0)
a.components.locomotor={}
scene={entity(2,"spider",5,0),entity(3,"spider_warrior",-3,4),entity(4,"spider",-3,-4)}
for _,e in ipairs(scene) do e.components.combat.target=a end
local threats=E.threats(a,{},true)
assert(#threats==3)
for _,role in ipairs({"wendy","wickerbottom","wathgrithr","wilson"}) do
    a.prefab=role
    local exit=E.escape_point(a,threats,{})
    assert(exit and exit.id:find("spider_gap:") and exit.x^2+exit.z^2>=64)
end
-- A valid move can still leave the actor wedged in place. Change bearing
-- before the next bite, and don't immediately choose the rejected exit again.
local moves={}
local reject=false
local server=require("jev_companion_server").new({
    now=G.GetTime,dead=no,position=E.position,threats=function() return threats end,
    escape_point=E.escape_point,stop=function() end,
    move=function(_,x,z) moves[#moves+1]={x=x,z=z};return not reject end})
local r={buddy=a,player={IsValid=yes},last_seen=10}
server.owners.player=r
server:tick()
local first=moves[1]
local function different(p,q)
    return p.x*q.x+p.z*q.z < .95*math.sqrt((p.x^2+p.z^2)*(q.x^2+q.z^2))
end
now=11;reject=true;server:tick()
local second=moves[#moves]
assert(different(first,second),"accepted but stationary")
now=11.5;reject=false;server:tick()
assert(different(second,moves[#moves]),"rejected exit")
scene[4]=entity(5,"spiderden",-4,0)
local side=E.escape_point(a,threats,{})
assert(not side or side.x>=0,"do not go deeper into nest")
scene[4].components.burnable={IsBurning=yes}
side=E.escape_point(a,threats,{})
assert(not side or side.x>=0,"fire")
G.TheWorld.Pathfinder.IsClear=no
assert(not E.escape_point(a,threats,{}),"obstacle")
G.TheWorld.Pathfinder.IsClear=yes
G.TheWorld.Map.IsPassableAtPoint=no
assert(not E.escape_point(a,threats,{}),"water")
