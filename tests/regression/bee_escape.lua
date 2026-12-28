package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local function yes() return true end
local function no() return false end
local scene={}
local G={GetTime=function() return 10 end,TheSim={FindEntities=function() return scene end},
    TheWorld={Map={IsPassableAtPoint=yes,IsAboveGroundAtPoint=yes},Pathfinder={IsClear=yes}}}
local E=require("jev_companion_world").new(G)
local P=require("jev_companion_perception").new(G,E)
local function entity(id,name,x,z)
    return {GUID=id,prefab=name,IsValid=yes,HasTag=no,components={combat={},health={IsDead=no}},
        Transform={GetWorldPosition=function() return x,0,z end}}
end
local a=entity(1,"winona",0,0)
a.components.locomotor={}
local goal={goal={x=16,z=0}}
local function straight()
    return P.point(a,{point_id="4:0",x=16,z=0})
end
for _,name in ipairs({"bee","beehive","beebox"}) do
    scene={entity(2,name,13,0)}
    assert(straight() and #E.threats(a,{})==0,"neutral bees and ordinary hives")
end
scene={entity(2,"wasphive",14,0)}
assert(not straight(),"avoid crossing a wasp hive before it spawns defenders")
scene={entity(2,"killerbee",14,0)}
assert(not straight() and #E.threats(a,{})==0,"detour before acquiring aggro")
assert(#P.observe(a,scene).points>0,"side exits available")
scene={entity(2,"killerbee",10,0)}
local t=E.threats(a,{})
assert(#t==1 and not t[1].targeting_buddy)
local flank=E.escape_point(a,t,goal)
assert(flank.x==0 and math.abs(flank.z)>=12,"sidestep while the bee has not targeted us")
scene[1].components.combat.target=a
assert(E.escape_point(a,E.threats(a,{}),goal).x<0,"pull away when pursued")
scene={entity(2,"killerbee",11,0)}
assert(#E.threats(a,{})==0 and #E.threats(a,{escape={}})==1,"leave a buffer on exit")
scene[1].components.health.IsDead=yes
assert(straight(),"dead bees do not steer")
scene={entity(2,"killerbee",8,0)}
a.components.skilltreeupdater={IsActivated=function(_,skill) return skill=="wormwood_bugs" end}
assert(straight() and #E.threats(a,{})==0,"ignore unprovoked bees with the relevant skill")
scene[1].components.combat.target=a
assert(not straight() and #E.threats(a,{})==1,"an actual attacker still matters")
a.components.skilltreeupdater=nil
scene={entity(2,"killerbee",5,0),entity(3,"killerbee",-3,4),entity(4,"killerbee",-3,-4)}
for _,e in ipairs(scene) do e.components.combat.target=a end
local swarm=E.threats(a,{})
assert(#swarm==3)
local gap=E.escape_point(a,swarm,goal)
assert(gap and gap.heading and gap.x^2+gap.z^2>=12^2,"break a three-bee enclosure")
assert(E.escape_point(a,swarm,goal).id==gap.id,"keep a stable opening")
for _,h in ipairs(swarm) do
    local t=math.max(0,math.min(1,(gap.x*h.x+gap.z*h.z)/(gap.x^2+gap.z^2)))
    assert((h.x-t*gap.x)^2+(h.z-t*gap.z)^2>3^2,"avoid close passes")
end
local fire=entity(5,"fire",gap.x/2,gap.z/2)
fire.HasTag=function(_,tag) return tag=="fire" end
scene[4]=fire
local other=E.escape_point(a,swarm,goal)
assert(other and other.id~=gap.id,"fire blocks the preferred gap")
scene[4]=nil
G.TheWorld.Pathfinder.IsClear=function(_,x,y,z,tx,ty,tz) return tx>=3 and math.abs(tz)<.01 end
assert(not E.escape_point(a,swarm,goal),"never run straight through a bee")
G.TheWorld.Pathfinder.IsClear=yes
G.TheWorld.Map.IsAboveGroundAtPoint=function(_,px,py,pz) return px*px+pz*pz<4 end
assert(not E.escape_point(a,swarm,goal),"no escape over water")
G.TheWorld.Map.IsAboveGroundAtPoint=yes
scene[4]=entity(6,"bishop",gap.x/2,gap.z/2)
local mixed=E.escape_point(a,swarm,goal)
assert(mixed and mixed.x*gap.x+mixed.z*gap.z<=.01,"do not approach a bishop")
scene={}
assert(straight() and #E.threats(a,{})==0,"resume normal routes after contact")

-- A stationary den was interrupting an armed probe before the web was in reach.
local den=entity(30,"spiderden",5.9,0)
den.HasTag=function(_,tag) return tag=="hostile" end
scene={den}
G.TheWorld.state={isday=true}
G.EQUIPSLOTS={HANDS="hands"}
local probe={active={op="move",x=2.3,z=0}}
assert(#E.threats(a,probe)==1,"unarmed")
local hand=entity(31,"spear_wathgrithr",0,0)
hand.components.equippable={}
a.components.inventory={GetEquippedItem=function() return hand end}
assert(#E.threats(a,probe)==0,"armed daytime probe can reach near edge")
assert(E.arrived(a,2.3,0,{}) and not E.arrived(a,2.3,0,probe.active),"ordinary tolerance cannot end web probe")
assert(E.arrived(a,.5,0,probe.active),"stop at intended point even without contact")
a.components.locomotor.wasoncreep=true
assert(E.arrived(a,2.3,0,probe.active) and not E.arrived(a,3,0,probe.active),"native contact near destination")
a.components.locomotor.wasoncreep=false
assert(#E.threats(a,{})==1 and #E.threats(a,{active={op="move",x=9,z=0}})==1,"no route through den")
assert(#E.threats(a,{active={op="search",x=2.3,z=0}})==1,"ordinary search still avoids dens")
G.TheWorld.state.isday=false
assert(#E.threats(a,probe)==1,"no probing after daylight")
G.TheWorld.state.isday=true
local spider=entity(32,"spider",4,0)
spider.components.combat.target=a
scene={den,spider}
assert(#E.threats(a,probe)==1 and E.threats(a,probe)[1].prefab=="spider","live attacker still triggers retreat")
