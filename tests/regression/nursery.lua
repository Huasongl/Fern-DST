-- Lua 5.1. Exercise native camp census, candidate selection and route lighting.
package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local N=require("jev_nursery")
local function yes() return true end
local function no() return false end
local G={TheWorld={state={isnight=false}},TheSim={GetLightAtPoint=yes},
    Vector3=function(x,y,z) return {x=x,z=z} end}
local E={scan_radius=20,now=function() return 1 end,valid_point=yes,clear_collect_path=yes,
    position=function(e) return e.x,e.z end,
    distance=function(a,e) return math.sqrt((a.x-e.x)^2+(a.z-e.z)^2) end}
local root={IsValid=yes,prefab="dug_berrybush",components={deployable={CanDeploy=yes}}}
local a={x=0,z=0,components={inventory={FindItems=function(_,fn) assert(fn(root)) return {root} end}}}
local s={places={home={x=0,z=0}},buddy={inventory={dug_berrybush=3}},
         containers={{guid=12,x=1,z=0},{guid=13,x=6,z=0}}}
local function plant(id,prefab,x,z,transplanted,barren)
    return {GUID=id,prefab=prefab,IsValid=yes,HasTag=no,x=x,z=z,
        components={pickable={CanBePicked=yes,IsBarren=barren and yes or no,transplanted=transplanted}}}
end
local wild=plant(1,"grass",14,0,false,false)
assert(N.wild(wild))
wild.components.pickable.CanBePicked=no
assert(not N.wild(wild))
local camp={plant(2,"grass",2,1,true,true),plant(3,"sapling",1,1,true,true),wild}
assert(not N.wild(camp[1]))
for i=1,20 do camp[#camp+1]=plant(i+10,"berrybush",-3-(i%4),math.floor(i/4),true,true) end
local report=N.scan(G,E,a,s,camp)
assert(report.full and report.plants.berrybush==20 and report.barren.berrybush==20)
assert(report.plants.grass==1 and report.barren.grass==1 and not report.barren.sapling)
assert(report.target.prefab=="berrybush")
assert(report.site and report.site.prefab=="dug_berrybush")
a.x=42
report=N.scan(G,E,a,s,{})
assert(not report.full and report.plants.berrybush==20 and not report.site and not report.target)
a.x=0
G.TheWorld.state.isnight=true
G.TheSim.GetLightAtPoint=function(_,x,y,z)
    local r=x*x+z*z
    return (r>3 and r<20) and 0 or 1
end
report=N.scan(G,E,a,s,camp)
assert(not report.site and not report.target and #report.lit_bins==1 and report.lit_bins[1]==12)
G.TheSim.GetLightAtPoint=function() return 1 end
assert(N.reachable(G,E,a,7,0))
E.clear_collect_path=no
assert(not N.reachable(G,E,a,7,0))
E.clear_collect_path=yes
E.valid_point=no
assert(not N.reachable(G,E,a,7,0))
s.places.home.x=50
assert(not N.scan(G,E,a,s,{}).plants)
print("nursery ok")
