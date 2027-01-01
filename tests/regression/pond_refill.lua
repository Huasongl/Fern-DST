-- D8: a farmer with an empty watering can at a pond after the trip expired.
local state={isdusk=true,season="autumn"}
local G={ACTIONS={FILL="FILL"}, EQUIPSLOTS={HANDS=1}, GetTime=function() return 160 end,
    TheWorld={state=state}, BufferedAction=function(a,e,op,i) return {target=e,item=i,op=op} end}
local threat=false
local E={distance=function(a,e) return e.range end, position=function(e) return e.x,e.z end,
    threats=function() return threat and {1} or {} end}
local a={components={inventory={GetEquippedItem=function() end}}}
local uses=0
local item={IsValid=function() return true end,
    components={finiteuses={GetUses=function() return uses end}}}
local equipped=true
local pond={prefab="pond",GUID=50,x=125,z=385,range=6.64,
    components={watersource={available=true}},HasTag=function(_,s) return s=="watersource" end}
local care=require("jev_farm_care").new(G,E,function(_,_,action)
    assert(action.op=="FILL" and action.target==pond and action.item==item)
    return true
end,function() return true end,function(_,empty)
    if equipped and ((empty and uses==0) or (not empty and uses>0)) then return item end
end,8)
local function offered(field)
    local report={has_field=field~=false,near_home=false,options={},dry=0}
    care.scan(a,{x=0,z=0},{},report,{pond})
    assert(report.water_trip==nil)
    if #report.options==0 then return false end
    assert(report.empty_can and report.options[1].id=="fill_50")
    return true
end
assert(offered() and not offered(false))
state.isdusk=false;state.isnight=true;assert(not offered())
state.isnight=false;state.isday=true;assert(offered())
threat=true;assert(not offered());threat=false
state.israining=true;assert(not offered());state.israining=false
state.season="winter";assert(not offered());state.season="autumn"
pond.range=8.1;assert(not offered());pond.range=8
pond.frozen=true;assert(not offered());pond.frozen=false
pond.prefab="pond_mos";assert(not offered());pond.prefab="pond"
equipped=false;assert(not offered());equipped=true
local q={op="farm_fill"}
pond.components.watersource.available=false;assert(not offered() and not care.start(a,q,pond))
pond.components.watersource.available=true;assert(offered() and care.start(a,q,pond))
assert(care.progress(a,q)=="failed")
uses=10
assert(care.progress(a,q)=="completed" and not offered())
-- A real garden well works only locally, with an available source and a dry plot.
uses=0
pond.prefab="zx_well"
assert(not offered())
local function well(dry)
    local report={near_home=true,has_field=true,options={},dry=dry}
    care.scan(a,{x=125,z=385},{},report,{pond})
    return report.options[1]
end
assert(not well(0) and well(1).product=="zx_well")
threat=true;assert(not well(1));threat=false
state.isnight=true;assert(not well(1));state.isnight=false
pond.components.watersource.available=false;assert(not well(1))
pond.components.watersource.available=true
q={op="farm_fill"}
assert(care.start(a,q,pond) and care.progress(a,q)=="failed")
uses=10
assert(care.progress(a,q)=="completed" and not well(1))
