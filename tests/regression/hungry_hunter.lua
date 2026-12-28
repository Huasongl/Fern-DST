-- Deliberate, daylight hunts need a battle spear. Guard duty retains the full kit.
local duel=require("jev_tallbird_duel")
local crowd={}
local G={TheWorld={state={isday=true}},EQUIPSLOTS={HEAD="head",HANDS="hands"},
    TheSim={FindEntities=function() return crowd end}}
local hp=.48
local E={health_ratio=function() return hp end,position=function() return 0,0 end,threats=function() return {} end}
local hand={prefab="spear_wathgrithr"}
local inv={GetEquippedItem=function(_,slot) if slot=="hands" then return hand end end,FindItem=function() end}
local bird={GUID=1,prefab="tallbird",components={}}
local a={prefab="wathgrithr",_jev_companion_owner=true,components={
    inventory=inv,hunger={IsStarving=function() return true end}}}
assert(duel.safe(G,E,a,bird,false))
assert(not duel.safe(G,E,a,bird,true))
crowd={bird,{GUID=2,prefab="tallbird",components={}}}
assert(not duel.safe(G,E,a,bird,false))
crowd={}
hp=.2
assert(not duel.safe(G,E,a,bird,false))
hp=1
hand.prefab="pickaxe"
assert(not duel.safe(G,E,a,bird,false))
hand.prefab="spear_wathgrithr"
G.TheWorld.state.isnight=true
assert(not duel.safe(G,E,a,bird,false))
