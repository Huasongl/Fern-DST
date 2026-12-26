local frogs={}
local state={isspring=true,israining=true,precipitationrate=.2,moistureceil=10}
local G={TheSim={FindEntities=function() return frogs end},TheWorld={state=state,components={frograin={}}},
         TUNING={FROG_RAIN_PRECIPITATION=.5,FROG_RAIN_MOISTURE=5}}
local E=require("jev_companion_world").new(G)
local P=require("jev_companion_perception").new(G,E)
local function entity(i)
    return {GUID=i,components={combat={}},prefab="frog",IsValid=function() return true end,
            HasTag=function(_,tag) return tag=="hostile" end,
            Transform={GetWorldPosition=function() return i==0 and 0 or 3,0,0 end}}
end
local actor=entity(0)
actor.prefab="winona"
for i=1,9 do frogs[i]=entity(i) end
assert(not P.frog_alert(actor,frogs) and #E.threats(actor)==0)
frogs[1].components.combat.target=actor
assert(#E.threats(actor)==1)
frogs[1].components.combat.target=nil
frogs[10]=entity(10)
assert(P.frog_alert(actor,frogs) and #E.threats(actor)==10)
frogs[10]=nil
state.precipitationrate=.8
assert(P.frog_alert(actor,frogs) and #E.threats(actor)==9)
G.TheWorld.topology={overrides={frograin="never"}}
assert(not P.frog_alert(actor,frogs))
-- A second hostile frog should not turn an explicit hunt into a guard interrupt.
actor.prefab="wathgrithr"
actor._jev_companion_owner="test"
actor.GetDistanceSqToInst=function() return 9 end
actor.components.health={IsDead=function() return false end}
actor.components.combat.CanTarget=function() return true end
for _,e in ipairs(frogs) do
    e.components.health=actor.components.health
    e.components.combat.target=actor
end
local r={buddy=actor,portal_auto=true,active={op="attack",attack_target=frogs[1]}}
assert(E.guard_target(r,1)==nil)
r.active=nil
assert(E.guard_target(r,2)~=nil)
actor.components.health.GetPercent=function() return .35 end
assert(E.guard_target(r,3)==nil)
print("frog routing checks passed")
