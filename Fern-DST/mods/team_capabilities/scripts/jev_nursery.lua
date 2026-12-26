-- Exact local counts are independent of the short work-target and barren lists.
local M={}
local Space=require("jev_layout/space")
local Rows=require("jev_layout/planting/rows")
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

local function site(G,E,a,home,entities,items,batch,bag)
    local area=Space.read(G,E,home,entities)
    for _,name in ipairs(roots) do
        local item=items[name]
        if item then
            for _,p in ipairs(Rows.sites(area,name)) do
                if (not batch or (bag[name] or 0)>=p.remaining) and M.reachable(G,E,a,p.x,p.z)
                    and item.components.deployable:CanDeploy(G.Vector3(p.x,0,p.z)) then
                    return {prefab=name,x=p.x,z=p.z,remaining=p.remaining}
                end
            end
        end
    end
end

function M.camp_sites(G,E,a,name,cx,cz,radius)
    local h=(a._jev_companion_places or {}).home
    if not h or dist2(cx,cz,h)>144 then return end
    if name=="pinecone" or name=="acorn" or name=="twiggy_nut" then
        return Rows.woodlot(Space.read(G,E,h),cx,cz,radius)
    end
    if not crops[name:match("^dug_(.+)$")] then return end
    return Rows.sites(Space.read(G,E,h),name,cx,cz,radius)
end

-- Recheck the actual spot after walking or another buddy placing something.
function M.valid_site(G,E,a,name,x,z)
    local h=(a._jev_companion_places or {}).home
    local k=crops[name:match("^dug_(.+)$")]
    if not h or not k or dist2(x,z,h)>144 or dist2(x,z,h)<49 then return false end
    return Space.fit(Space.read(G,E,h),x,z,Space.kind(k))~=nil and M.reachable(G,E,a,x,z)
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
    local plants,barren={},{}
    local best,rank
    for _,e in ipairs(entities) do
        local is_hearth=e.prefab=="campfire" or e.prefab=="firepit" or e.prefab=="coldfire" or e.prefab=="coldfirepit"
        if e:IsValid() and not e:HasTag("INLIMBO") and (is_hearth or not e:HasTag("burnt")) then
            local k=crops[e.prefab]
            if k or e:HasTag("structure") or e:HasTag("fire") or e.prefab=="campfire" or e.prefab=="firepit" then
                local x,z=E.position(e)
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
                stock.site=site(G,E,a,home,entities,items,state.farm and not state.farm.solo_storage,bag)
                break
            end
        end
    end
    data.site=stock.site
    return data
end
return M
