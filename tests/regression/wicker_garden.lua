package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local function yes() return true end
local function no() return false end
local now=12
local bush={prefab="berrybush",HasTag=no,components={pickable={CanBePicked=no,IsBarren=no,task={}}}}
local G={TheWorld={state={isday=false}},TheSim={FindEntities=function(_,x,y,z,d,_,exclude,include)
    assert(d==30 and exclude[1]=="magicgrowth" and include[1]=="plant")
    return {bush}
end}}
local E={position=function() return 0,0 end, now=function() return now end, dead=no}
local P=require("jev_nextgen_primitives").new(G,E,{})
local uses=3
local item={IsValid=yes,prefab="book_horticulture",components={
    book={},finiteuses={GetUses=function() return uses end}}}
local cap={IsValid=yes,prefab="blue_cap",components={perishable={IsFresh=yes}}}
local san={current=100,max=250}
local a={prefab="wickerbottom",_jev_companion_slot={id="buddy1"},components={
    inventory={itemslots={item,cap}}, sanity=san, reader={Read=function(_,i)
        assert(i==item)
        uses=uses-1
        san.current=san.current-33
        return true
    end}}}
local F=require("jev_home_farm").new(G,E)
a.components.inventory.FindItems=function() return {} end
local function farm_check()
    local _,why=F.start(a,{op="farm_plow",args={}})
    return why
end
assert(not F.can_mark_bin(a))
assert(farm_check()=="no_plow_or_site")
a.userid="someone"
assert(farm_check()=="farmer_only")
a.userid=nil
a.prefab="wendy"
assert(farm_check()=="farmer_only")
a.prefab="wickerbottom"
local view=P.library(a)
assert(view.books[1].uses==3 and view.books[1].above_floor)
assert(view.garden.berries==1 and view.fresh_caps.blue_cap==1)
local q={op="use_inventory_item",args={prefab=item.prefab}}
assert(P.start(a,q,{}))
bush.components.pickable.task=nil
local status,why=P.step(a,q,{})
assert(status=="failed" and why=="no_growing_plants" and uses==3)
bush.components.pickable.task={}
assert(P.start(a,q,{}))
status,why=P.step(a,q,{})
assert(status=="completed" and why=="book_read" and uses==2 and san.current==67)
assert(not P.start(a,q,{}))
san.current=170
assert(P.start(a,q,{}))
status,why=P.step(a,q,{})
assert(status=="failed" and why=="growth_pending" and uses==2)
now=now+10
cap.components.perishable.IsFresh=no
bush.components.pickable.IsBarren=yes
view=P.library(a)
assert(not view.garden.settling and view.garden.candidates==0 and not view.fresh_caps.blue_cap)
