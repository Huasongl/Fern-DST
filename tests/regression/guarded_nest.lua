local duel=require("jev_tallbird_duel")
local crowd={}
local G={TheWorld={state={isday=true}},EQUIPSLOTS={HEAD="head",HANDS="hand",BODY="body"},
    TheSim={FindEntities=function() return crowd end}}
local hp,path=1,true
local E={health_ratio=function() return hp end,position=function(e) return e.x,0 end,
    distance=function(a,b) return math.abs(a.x-b.x) end,
    valid_point=function() return true end,clear_collect_path=function() return path end}
local gear={hand={prefab="spear",components={weapon={}}},head={components={armor={condition=12}}}}
local inv={GetEquippedItem=function(_,slot) return gear[slot] end,IsFull=function() return false end}
local a={x=-6,prefab="wickerbottom",_jev_companion_owner=true,
    components={inventory=inv,hunger={IsStarving=function() return false end}}}
local spawner={childreninside=0,childrenoutside={}}
local nest={x=0,prefab="tallbirdnest",components={childspawner=spawner}}
local bird={x=10,GUID=42,prefab="tallbird",components={health={IsDead=function() return false end},combat={}},
    IsValid=function() return true end,HasTag=function() return false end}
local function lure() return duel.nest_lure(G,E,a,nest) end
for _,role in ipairs({"wickerbottom","wendy","wilson","wathgrithr"}) do
    a.prefab=role
    assert(duel.clear_nest(G,E,a,nest) and not lure())
end
a.prefab="wickerbottom"
spawner.childrenoutside[bird]=bird
crowd={bird}
assert(not duel.clear_nest(G,E,a,nest))
assert(lure().guard_guid==42 and lure().return_x==-6)
gear.head.components.armor.condition=0
assert(not lure())
gear.head.components.armor.condition=12
hp=.3
assert(not lure())
hp=1
path=false
assert(not lure())
path=true
bird.x=-8
assert(not lure())
bird.x=10
bird.components.combat.target=a
assert(not lure())
bird.components.combat.target=nil
crowd[2]={prefab="tallbird",components={}}
assert(not lure())
crowd[2]=nil
G.TheWorld.state.isday=false
assert(not lure())
