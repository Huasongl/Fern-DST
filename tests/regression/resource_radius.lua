package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local function yes() return true end
local function no() return false end
local G={GetTime=function() return 120 end, Ents={}, ACTIONS={MINE={}},
    TUNING={TOTAL_DAY_TIME=480},TheSim={},TheWorld={Map={IsPassableAtPoint=yes,IsAboveGroundAtPoint=yes},
    Pathfinder={IsClear=yes}},pcall=function() return true,string.rep("a",64) end}
local function entity(id,prefab,x,components)
    local e={GUID=id,prefab=prefab,IsValid=yes,HasTag=no,components=components,
        Transform={GetWorldPosition=function() return x,0,0 end}}
    G.Ents[id]=e
    return e
end
local actor=entity(1,"wigfrid",0,{inventory={CanAcceptCount=function() return 1 end},locomotor={}})
function actor:GetDistanceSqToInst(e) return (e.Transform:GetWorldPosition())^2 end
for _,limit in ipairs({10,15,20,25}) do
    local radius=math.min(limit,20)
    local E=require("jev_companion_world").new(G,nil,nil,nil,nil,{scan_radius=limit})
    local A=require("jev_companion_actions").new(G,E)
    local P=require("jev_companion_perception").new(G,E)
    for _,x in ipairs({15,18,20,20.1}) do
        local item=entity(2,"goldnugget",x,{inventoryitem={canbepickedup=true,IsHeld=no}})
        local rock=entity(3,"rock2",x,{workable={CanBeWorked=yes,GetWorkLeft=function() return 2 end,
            GetWorkAction=function() return G.ACTIONS.MINE end}})
        local bush=entity(4,"berrybush",x,{pickable={IsBarren=no,CanBePicked=no,cycles_left=2,targettime=360}})
        function G.TheSim:FindEntities(_,_,_,r) assert(r==radius);return {item} end
        assert((E.collect_target(actor,item.GUID)~=nil)==(x<=radius))
        assert((A.work_target(actor,rock.GUID)~=nil)==(x<=radius))
        assert((E.search_found(actor,{"goldnugget"})==true)==(x<=radius))
        assert(not E.search_found(actor,{"goldnugget"},{[item.GUID]=true}))
        local seen=P.observe(actor,{bush})
        assert(seen.resource_radius==radius and seen.growth_radius==radius)
        assert((#seen.growth==1)==(x<=radius))
    end
end
