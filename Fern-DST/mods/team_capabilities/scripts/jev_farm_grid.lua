-- Per-tile preparation. Only observed entities count; stale coordinates cannot authorize a seed.
local M={}
local function mound(e)
    return e and e:IsValid() and e.prefab=="farm_soil" and e:HasTag("soil")
        and not e:HasTag("farm_plant") and not e:HasTag("NOCLICK") and not e:HasTag("NOBLOCK")
        and not e:HasTag("INLIMBO") and not e:HasTag("fire")
end
M.mound=mound

local function shovel(G,a)
    local t=a.components.inventory:GetEquippedItem(G.EQUIPSLOTS.HANDS)
    if t and t:IsValid() and t.components.tool and t.components.tool:CanDoAction(G.ACTIONS.DIG)
        and (not t.components.finiteuses or t.components.finiteuses:GetUses()>0) then return t end
end

-- Vanilla debris is DIG-workable. Loose farm_soil only listens for collapsesoil.
-- Provide a shovel stroke on the managed actor's current option, never a global DIG override.
function M.install(G,add,handler)
    local action=add("JEV_LEVEL_MOUND","铲平空土堆",function(act)
        local a,e=act.doer,act.target
        if not G.TheWorld.ismastersim or not act.jev_can_level or not a or not a:IsValid()
            or not mound(e) or not act.invobject or shovel(G,a)~=act.invobject
            or not act.jev_can_level(a,e) then return false end
        local uses=act.invobject.components.finiteuses
        e:PushEvent("collapsesoil")
        if mound(e) then return false end
        if uses then uses:OnUsedAsItem(G.ACTIONS.DIG,a,e) end
        act.jev_levelled=true
        return true
    end)
    handler("wilson",G.ActionHandler(action,"dig_start"))
end

function M.start(G,a,q,e,push,validate)
    local tool=shovel(G,a)
    if not tool or not mound(e) or not G.ACTIONS.JEV_LEVEL_MOUND then return false,"level_requires_shovel" end
    local act=G.BufferedAction(a,e,G.ACTIONS.JEV_LEVEL_MOUND,tool)
    act.jev_can_level=validate
    q.level_action=act
    return push(a,q,act)
end

local function cell(dx,dz)
    local i,j=math.floor(dx/1.3+.5),math.floor(dz/1.3+.5)
    if math.abs(i)<=1 and math.abs(j)<=1 and math.abs(dx-1.3*i)<.01 and math.abs(dz-1.3*j)<.01 then
        return 5+i+3*j
    end
end

-- Keep a completed row across scans and reloads. In a mixed old layout wait for
-- harvest before replacing any occupied row. Never offer a crop to the shovel.
M.cell=cell
function M.inspect(G,E,a,centres,entities,radius,inside,report,safe)
    local map=G.TheWorld.Map
    local ax,az=E.position(a)
    local ready,level,till={},nil,nil
    if #centres==0 then return ready end
    report.grid={}
    local visitors={}
    for _,v in ipairs(entities) do
        if v~=a and v:IsValid() and (v._jev_companion_slot or v:HasTag("player"))
            and not v:HasTag("playerghost") and not v:HasTag("INLIMBO") then
            local x,z=E.position(v)
            visitors[#visitors+1]={x=x,z=z}
        end
    end
    -- A passerby only masks the current cell for this scan. Keep the grid
    -- aligned and let other free cells run first, without moving the visitor.
    local function busy(s,x,z)
        for _,v in ipairs(visitors) do
            if (v.x-x)^2+(v.z-z)^2<.75^2 then
                s.occupied_now=true
                return true
            end
        end
        return false
    end
    for _,c in ipairs(centres) do
        local s={x=c.x,z=c.z,phase="approach"}
        report.grid[#report.grid+1]=s
        local dx,dz=math.abs(ax-c.x),math.abs(az-c.z)
        if report.plowing then s.phase="plowing"
        elseif (dx+2)^2+(dz+2)^2<=radius^2 then
            local used,soils={},{}
            local irregular=false
            local plants,debris,occupied=0,0,0
            for _,e in ipairs(entities) do
                if safe(e) and (e.prefab=="farm_soil" or e.prefab=="farm_soil_debris" or
                    e:HasTag("farm_plant") or e:HasTag("weed")) then
                    local x,z=E.position(e)
                    local cx,_,cz=map:GetTileCenterPoint(x,0,z)
                    if cx==c.x and cz==c.z then
                        if e.prefab=="farm_soil_debris" or e:HasTag("weed") or e:HasTag("farm_plant_killjoy") then
                            debris=debris+1
                        elseif mound(e) or e:HasTag("farm_plant") then
                            local idx=cell(x-c.x,z-c.z)
                            if not idx or used[idx] then irregular=true
                            else used[idx]=true;occupied=occupied+1 end
                            if mound(e) then
                                soils[#soils+1]={id=e.GUID,idx=idx,x=x,z=z}
                            else plants=plants+1 end
                        end
                    end
                end
            end
            s.aligned,s.crops,s.mounds,s.debris=occupied,plants,#soils,debris
            if debris>0 then s.phase="clear_debris"
            elseif irregular and plants>0 then s.phase="wait_harvest"
            elseif irregular then
                s.phase="level"
                -- Clear the on-grid outliers first so no original soil can
                -- survive by becoming the last apparently aligned mound.
                table.sort(soils,function(u,v)
                    if (u.idx==nil)~=(v.idx==nil) then return u.idx~=nil end
                    return u.id<v.id
                end)
                level=level or soils[1].id
            elseif occupied==9 then
                s.phase="ready"
                for _,v in ipairs(soils) do
                    if not busy(s,v.x,v.z) then ready[v.id]=v.idx end
                end
            else
                s.phase="blocked"
                for _,idx in ipairs({1,2,3,4,6,7,8,9,5}) do
                    if not used[idx] then
                        local x=c.x+1.3*((idx-1)%3-1)
                        local z=c.z+1.3*(math.floor((idx-1)/3)-1)
                        if inside(x,z) and not busy(s,x,z) and map:CanTillSoilAtPoint(x,0,z,false) then
                            s.phase="till"
                            till=till or {id="till_"..math.floor(10*x+.5).."_"..math.floor(10*z+.5),
                                          action="farm_till",x=x,z=z}
                            break
                        end
                    end
                end
            end
        end
    end
    if level then
        if shovel(G,a) then
            table.insert(report.options,{id="level_"..level,action="farm_level",target_guid=level})
        else report.need_shovel=true end
    end
    if till then
        if report.hoe_equipped then table.insert(report.options,till)
        else report.need_hoe=true end
    end
    return ready
end
return M
