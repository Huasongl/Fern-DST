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
assert(not E.guard_target(r,1.3),"opening: don't auto-guard")
G.EQUIPSLOTS={HEAD="head",HANDS="hands"}
state.isday=true
local pick=entity(31)
pick.prefab="pickaxe"
pick.components.equippable={}
actor.components.inventory={hands=pick,GetEquippedItem=function(self,k) return self[k] end}
assert(E.guard_target(r,1.55),"daylight pick counter when targeted")
r.guard_enemy=frogs[2]
assert(E.guard_target(r,1.56)==frogs[2],"finish the current frog first")
frogs[2].components.combat.target=nil
actor.components.health.GetPercent=function() return .55 end
assert(E.guard_target(r,1.57)==frogs[1],"next frog gets a counter during scan cooldown")
r.guard_enemy=nil
G.Ents={[31]=pick}
r.active={op="equip",item_guid=31}
assert(not E.guard_target(r,1.58) and r.frog_equip==r.active,"finish equipping before counter")
r.active=nil
state.isday=false;state.isdusk=true
assert(E.guard_target(r,1.59),"dusk counter immediately after equip")
actor.components.health.GetPercent=function() return .49 end
assert(not E.guard_target(r,2.1),"retreat when badly hurt")
actor.components.health.GetPercent=nil
state.isday=true;state.isdusk=false
r.guard_scan=nil
for _,e in ipairs(frogs) do e.components.combat.target=nil end
assert(not E.guard_target(r,1.81),"no automatic hunt for idle frogs")
for _,e in ipairs(frogs) do e.components.combat.target=actor end
local mixed=entity(10)
mixed.prefab="knight"
mixed.components.combat.target=actor
frogs[10]=mixed
assert(not E.guard_target(r,2.1),"do not counter next to an attacking knight")
frogs[10]=nil
state.isday=false
assert(not E.guard_target(r,2.4),"do not stow a light at night")
r.guard_scan=nil
local pot=entity(22)
pot.prefab="cookpot"
pot.components.stewer={}
G.Ents={[22]=pot}
actor._jev_guard_pot=22
actor._jev_guard_fed=true
actor.components.hunger={current=90,max=120}
local helm,spear=entity(23),entity(24)
helm.prefab="wathgrithrhat"
helm.components.armor={GetPercent=function() return .8 end}
spear.prefab="spear_wathgrithr"
spear.components.equippable={}
helm.components.equippable={}
actor.components.inventory={hands=spear,head=helm,GetEquippedItem=function(self,k) return self[k] end}
r.active={op="attack",attack_target=frogs[1]}
assert(not E.guard_target(r,1.6),"equipped hunter keeps explicit hunt")
r.active=nil
assert(E.guard_target(r,2)~=nil)
actor.components.health.GetPercent=function() return .35 end
assert(E.guard_target(r,3)==nil)
print("frog routing checks passed")
