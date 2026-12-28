package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local world={season="autumn",isday=true}
local E=require("jev_companion_world").new({TheWorld={state=world}})
local function valid() return true end
local a={IsValid=valid,components={}}
local pet={IsValid=valid,_playerlink=a}
local bond={summoned=true,ghost=pet}
a.components.ghostlybond=bond
function pet:ListenForEvent(name,fn)
    assert(name=="onhitother" and not self.listener)
    self.listener=fn
end
assert(E.observe_sister_hits(a,pet)==0)
pet:listener({target={prefab="tallbird"},damageresolved=0,damage=20})
assert(E.observe_sister_hits(a,pet)==0)
pet:listener({target={prefab="tallbird"},damageresolved=20})
assert(E.observe_sister_hits(a,pet)==1)
bond.summoned=false
pet:listener({target={prefab="frog"},damage=20})
assert(E.observe_sister_hits(a,nil)==1)
bond.summoned=true
pet:listener({target={prefab="spider"},damage=10})
assert(E.observe_sister_hits(a,pet)==2)
local function health(h,m)
    return {currenthealth=h,maxhealth=m,GetPercent=function(self) return self.currenthealth/self.maxhealth end}
end
a.components.health=health(150,150)
a.components.hunger={current=80}
a.components.inventory={IsFull=function() return false end}
pet.components={health=health(200,300),combat={target={IsValid=valid,prefab="frog"}}}
local d=7
function a:GetDistanceSqToInst(e) assert(e==pet) return d*d end
local function read()
    local state={}
    E.sister_status(a,state)
    return state
end
local s=read()
assert(s.sister_ready and not s.sister_reason and s.sister_combat_hits==2)
assert(s.sister_target=="frog" and s.sister_distance==7)
assert(s.sister_health==200 and s.sister_health_max==300)
d=13
assert(read().sister_reason=="too_far")
d=5
pet.components.health.currenthealth=60
assert(read().sister_reason=="sister_hurt")
pet.components.health.currenthealth=270
world.isnight=true
assert(read().sister_reason=="night")
bond.summoned=false
s=read()
assert(not s.sister_ready and not s.sister_health and not s.sister_distance and s.sister_reason=="not_summoned")
