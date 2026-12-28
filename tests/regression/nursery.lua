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
local extra=plant(120,"berrybush_juicy",13,0,true,false)
local outer=N.scan(G,E,a,s,{camp[4],extra,extra,wild})
assert(outer.full and outer.plants.berrybush==1 and outer.visible.plants.berrybush==2)
assert(outer.visible.ready.berrybush==1)
a.x=12
outer=N.scan(G,E,a,s,{extra})
assert(not outer.full and outer.visible.plants.berrybush==1)
a.x=0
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
do
    local C=require("jev_continuous")
    local bush=plant(80,"berrybush",4,2,true,true)
    local p=bush.components.pickable
    local h={x=0,z=0}
    a._jev_companion_places={home=h}
    local state={places={home=h},buddy={inventory={}}}
    local function read() return N.scan(G,E,a,state,{bush}) end
    assert(read().barren.berrybush==1)
    assert(not N.receipt(E,a,wild,"picked"))
    local fertilize=N.receipt(E,a,bush,"fertilized")
    assert(not read().history.fertilized.berrybush)
    fertilize.confirm()
    fertilize.confirm()
    p.IsBarren=no
    assert(read().history.fertilized.berrybush==1 and read().ready.berrybush==1)
    local bag,success=0
    E.count=function() return bag end
    E.collect=function(_,t,callback) success=callback return true end
    E.nursery_pick=function() return N.receipt(E,a,bush,"picked") end
    local q={product="berries",before=0,started=0}
    assert(C.start_collect(E,a,q,{kind="pick",prefab="berrybush",product="berries"}))
    assert(not read().history.picked.berrybush)
    success()
    p.CanBePicked=no
    assert(not read().ready.berrybush and read().history.picked.berrybush==1)
    assert(not read().history.received.berries)
    bag=1
    assert(C.progress_collect(E,a,{},q,1)=="completed")
    assert(C.progress_collect(E,a,{},q,2)=="completed")
    assert(read().history.received.berries==1)
    a.x=80
    p.CanBePicked=yes
    assert(not read().full and not read().ready and not read().history.regrown.berrybush)
    a.x=0
    assert(read().ready.berrybush==1 and read().history.regrown.berrybush==1)
    assert(read().history.regrown.berrybush==1)
    bush.prefab="berrybush_juicy"
    bag=0
    q={product="berries_juicy",before=0,started=0}
    assert(C.start_collect(E,a,q,{kind="pick",prefab=bush.prefab,product=q.product,x=4,z=2}))
    success()
    p.CanBePicked=no
    assert(read().history.picked.berrybush==2 and not read().history.received.berries_juicy)
    bag=3
    assert(C.progress_collect(E,a,{},q,2)=="completed")
    assert(read().history.received.berries_juicy==3)
    h.x=100
    assert(not read().history.received.berries)
end
-- Wickerbottom day 10: a hearth at home excludes every candidate sprinkler
-- centre. It must not exclude every planting row as well.
do
    local pit={prefab="firepit",IsValid=yes,HasTag=no,x=0,z=0,components={}}
    local home={x=0,z=0}
    local objects={pit}
    G.TheSim.FindEntities=function() return objects end
    G.TheWorld.state.isnight=false
    G.TUNING={FIRE_DETECTOR_RANGE=15}
    E.valid_point=yes
    a._jev_companion_places={home=home}
    local space=require("jev_layout/space")
    assert(not space.read(G,E,home,objects).center)
    local sites=N.camp_sites(G,E,a,"dug_berrybush",0,0,12)
    assert(#sites>0,"no berry site near a firepit home")
    for _,p in ipairs(sites) do
        assert(N.valid_site(G,E,a,"dug_berrybush",p.x,p.z))
        assert((p.x^2+p.z^2)>=49 and (p.x^2+p.z^2)<=144)
    end
    assert(#N.camp_sites(G,E,a,"dug_berrybush",0,0,2)==0)
    local west=N.camp_sites(G,E,a,"dug_berrybush",-9,0,3)
    assert(#west>0)
    for _,p in ipairs(west) do
        assert((p.x+9)^2+p.z^2<=9)
    end
    s.places.home=home
    s.farm={}
    s.buddy.inventory.dug_berrybush=1
    local info=N.scan(G,E,a,s,objects)
    assert(info.full and info.site and info.site.remaining==4,"show a site for one held root")
    E.clear_collect_path=no
    a._jev_nursery=nil
    assert(not N.scan(G,E,a,s,objects).site)
    E.clear_collect_path=yes
    G.TheWorld.Map={IsPassableAtPoint=no}
    assert(#N.camp_sites(G,E,a,"dug_berrybush",0,0,12)==0)
end
print("nursery ok")
