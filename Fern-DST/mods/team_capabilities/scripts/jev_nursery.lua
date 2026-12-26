-- Exact local counts are independent of the short work-target and barren lists.
local M={}
local crops={grass="grass",sapling="sapling",berrybush="berrybush",berrybush2="berrybush",berrybush_juicy="berrybush"}
local roots={"dug_berrybush","dug_berrybush2","dug_berrybush_juicy","dug_sapling","dug_grass"}
local function dist2(x,z,p) return (x-p.x)^2+(z-p.z)^2 end

function M.wild(e)
    local p=e.components and e.components.pickable
    local w=e.components and e.components.witherable
    return crops[e.prefab] and p and not p.transplanted and not p:IsBarren()
        and not (w and w:IsWithered()) and p:CanBePicked() and not e:HasTag("burnt") or false
end

-- Check the actual route, including the return to the same illuminated patch.
function M.reachable(G,E,a,x,z)
    if not E.valid_point(a,x,z,15) or not E.clear_collect_path(a,{x=x,z=z}) then return false end
    if not G.TheWorld.state.isnight then return true end
    if not G.TheSim.GetLightAtPoint then return false end
    local ax,az=E.position(a)
    local steps=math.max(1,math.ceil(math.sqrt((ax-x)^2+(az-z)^2)))
    for i=0,steps do
        local light=G.TheSim:GetLightAtPoint(ax+(x-ax)*i/steps,0,az+(z-az)*i/steps)
        if not light or light<=((G.TUNING and G.TUNING.DARK_CUTOFF) or .1) then return false end
    end
    return true
end

local function spaced(x,z,occupied)
    for _,p in ipairs(occupied) do
        if dist2(x,z,p)<p.space*p.space then return false end
    end
    return true
end

local function site(G,E,a,home,occupied,items)
    for _,name in ipairs(roots) do
        local item=items[name]
        if item then
            for _,rad in ipairs({7,9.5,11.8}) do
                for i=0,23 do
                    local x=home.x+math.cos(i*math.pi/12)*rad
                    local z=home.z+math.sin(i*math.pi/12)*rad
                    if spaced(x,z,occupied) and M.reachable(G,E,a,x,z)
                        and item.components.deployable:CanDeploy(G.Vector3(x,0,z)) then
                        return {prefab=name,x=x,z=z}
                    end
                end
            end
        end
    end
end

function M.scan(G,E,a,state,entities)
    local home=state.places and state.places.home
    if not home or not home.x or not home.z then return end
    local ax,az=E.position(a)
    local full=math.sqrt(dist2(ax,az,home))+12<=(E.scan_radius or 20)
    local stock=a._jev_nursery
    if not stock or stock.x~=home.x or stock.z~=home.z then
        stock={x=home.x,z=home.z}
        a._jev_nursery=stock
    end
    local data={full=full,plants=stock.plants,barren=stock.barren}
    if not full then return data end
    local plants,barren,occupied={},{},{}
    local best,rank
    for _,e in ipairs(entities) do
        local is_hearth=e.prefab=="campfire" or e.prefab=="firepit" or e.prefab=="coldfire" or e.prefab=="coldfirepit"
        if e:IsValid() and not e:HasTag("INLIMBO") and (is_hearth or not e:HasTag("burnt")) then
            local k=crops[e.prefab]
            if k or e:HasTag("structure") or e:HasTag("fire") or e.prefab=="campfire" or e.prefab=="firepit" then
                local x,z=E.position(e)
                local fire=e.prefab=="campfire" or e.prefab=="firepit" or e:HasTag("fire")
                occupied[#occupied+1]={x=x,z=z,space=fire and 6.5 or k and 2.1 or 3}
                local p=k and e.components and e.components.pickable
                if p and p.transplanted and dist2(x,z,home)<=144 then
                    plants[k]=(plants[k] or 0)+1
                    if k~="sapling" and p:IsBarren() then
                        barren[k]=(barren[k] or 0)+1
                        local cost=E.distance(a,e)+(k=="grass" and 20 or 0)
                        if (not rank or cost<rank) and M.reachable(G,E,a,x,z) then
                            best={guid=e.GUID,prefab=e.prefab,x=x,z=z}
                            rank=cost
                        end
                    end
                end
            end
        end
    end
    stock.plants,stock.barren=plants,barren
    data.plants,data.barren,data.target=plants,barren,best
    if G.TheWorld.state.isnight then
        data.lit_bins={}
        for _,chest in ipairs(state.containers or {}) do
            if M.reachable(G,E,a,chest.x,chest.z) then
                data.lit_bins[#data.lit_bins+1]=chest.guid
            end
        end
    end
    local bag=state.buddy.inventory
    local signature=""
    for _,name in ipairs(roots) do signature=signature..":"..tostring(bag[name] or 0) end
    if signature~=stock.signature or not stock.time or E.now()-stock.time>=1
        or stock.night~=G.TheWorld.state.isnight then
        stock.signature,stock.time,stock.night=signature,E.now(),G.TheWorld.state.isnight
        stock.site=nil
        for _,name in ipairs(roots) do
            if (bag[name] or 0)>0 then
                local items={}
                local held=a.components.inventory:FindItems(function(i)
                    return i:IsValid() and i.components.deployable and i.prefab and crops[i.prefab:match("^dug_(.+)$")]
                end)
                for _,i in ipairs(held) do items[i.prefab]=i end
                stock.site=site(G,E,a,home,occupied,items)
                break
            end
        end
    end
    data.site=stock.site
    return data
end
return M
