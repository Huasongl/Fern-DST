package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local function yes() return true end
local function no() return false end
local scene={}
local G={GetTime=function() return 10 end,TheSim={FindEntities=function() return scene end},
    TheWorld={Map={IsPassableAtPoint=yes,IsAboveGroundAtPoint=yes},Pathfinder={IsClear=yes}}}
local E=require("jev_companion_world").new(G)
local function entity(id,name,x)
    return {GUID=id,prefab=name,IsValid=yes,HasTag=no,components={burnable={IsBurning=yes}},
        Transform={GetWorldPosition=function() return x,0,0 end}}
end
local actor=entity(1,"wendy",0)
actor.components.locomotor={}
actor.components.health={takingfiredamage=true}
scene={entity(2,"campfire",2.64)}
assert(not E.fire_threat(actor),"lit campfire alone")
scene[2]=entity(3,"acorn",.03)
actor.components.health.takingfiredamage=false
assert(not E.fire_threat(actor),"no native exposure")
actor.components.health.takingfiredamage=true
local h=E.fire_threat(actor)
assert(h and h.kind=="fire" and h.prefab=="acorn")
local received,moved
local env={now=G.GetTime,dead=no,fire_threat=E.fire_threat,threats=function() return {} end,
    guard_target=function() error("guard must yield") end,escape_point=E.escape_point,
    stop=function() end,move=function(_,x,z) moved={x=x,z=z} end,
    snapshot=function() return {} end,reply=function(_,p) received=p end}
local server=require("jev_companion_server").new(env)
local rec={buddy=actor,player={IsValid=yes},last_seen=10,combat_stance_until=12,
    next_threat_scan=11,active={id="test",op="attack",seq=1,args={}}}
server.owners.player=rec
server:tick()
assert(received.status=="interrupted" and received.reason=="fire_damage")
assert(moved and moved.x<0 and rec.escape.fire,"run away from the burning drops")
scene[2].components.burnable.IsBurning=no
assert(not E.fire_threat(actor))

-- Two opposing radii at a grid offset. No offered leg points directly
-- between both hazards, even though a lateral exit exists.
actor.Transform.GetWorldPosition=function() return 347.58,0,-242.7 end
local grass=entity(4,"grass",346.86)
grass.Transform.GetWorldPosition=function() return 346.86,0,-242.99 end
local fire=entity(5,"campfire",348.4)
fire.Transform.GetWorldPosition=function() return 348.4,0,-242.7 end
fire.components.fueled={IsEmpty=no}
scene={grass,fire}
local point=E.escape_point(actor,{E.fire_threat(actor)},{fire=true})
assert(point and (point.x-346.86)^2+(point.z+242.99)^2>25,"escape between burning grass and a fueled cooker")
assert((point.x-348.4)^2+(point.z+242.7)^2>25,"leave both fire radii")
assert(not E.escape_point(actor,{E.fire_threat(actor)},{}),"ordinary paths retain fire checks")
fire.prefab="evergreen"
assert(not E.escape_point(actor,{E.fire_threat(actor)},{fire=true}),"never ignore a second wildfire")
