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
    local partial
    for _,name in ipairs(roots) do
        local item=items[name]
        if item then
            for _,p in ipairs(Rows.sites(area,name)) do
                local enough=not batch or (bag[name] or 0)>=p.remaining
                if (enough or not partial) and M.reachable(G,E,a,p.x,p.z)
                    and item.components.deployable:CanDeploy(G.Vector3(p.x,0,p.z)) then
                    local point={prefab=name,x=p.x,z=p.z,remaining=p.remaining}
                    if enough then return point end
                    partial=point
                end
            end
        end
    end
    -- A single transplant is useful to the planner too. The batch scheduler
    -- still compares the real held count to the remaining spaces.
    return partial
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

local function ledger(a,home)
    local stock=a._jev_nursery
    if not stock or stock.x~=home.x or stock.z~=home.z then
        stock={x=home.x,z=home.z,pending={},history={fertilized={},picked={},received={},regrown={}}}
        a._jev_nursery=stock
    end
    return stock
end

local function add(t,key,n) t[key]=(t[key] or 0)+(n or 1) end

-- Only a successful native action on a transplanted camp plant counts.
-- A pick can drop berries on the ground. Count bag gains separately.
function M.receipt(E,a,e,operation)
    local home=(a._jev_companion_places or {}).home
    local k=e and crops[e.prefab]
    local p=k and e.components and e.components.pickable
    if not p or not p.transplanted or not home or not home.x or not home.z then return end
    local x,z=E.position(e)
    if dist2(x,z,home)>20^2 then return end
    local stock=ledger(a,home)
    local id=e.GUID
    local result={}
    function result.confirm()
        if result.done or stock~=a._jev_nursery then return end
        result.done=true
        add(stock.history[operation],k)
        if operation=="picked" then stock.pending[id]=k end
    end
    function result.received(product,n)
        if not result.done or n<=(result.count or 0) then return end
        add(stock.history.received,product,n-(result.count or 0))
        result.count=n
    end
    return result
end

function M.scan(G,E,a,state,entities)
    local home=state.places and state.places.home
    if not home or not home.x or not home.z then return end
    local ax,az=E.position(a)
    local full=math.sqrt(dist2(ax,az,home))+12<=(E.scan_radius or 20)
    local stock=ledger(a,home)
    local data={full=full,plants=stock.plants,barren=stock.barren,history=stock.history}
    -- Separate the exact inner census from all transplants actually visible
    -- within 20 of home. A partial scan must never erase unseen plants.
    local visible={plants={},ready={},barren={}}
    data.visible=visible
    local seen={}
    local plants,barren={},{}
    local ready,pending={},{}
    for guid,k in pairs(stock.pending) do pending[guid]=k end
    local best,rank
    for _,e in ipairs(entities) do
        local is_hearth=e.prefab=="campfire" or e.prefab=="firepit" or e.prefab=="coldfire" or e.prefab=="coldfirepit"
        if e:IsValid() and not e:HasTag("INLIMBO") and (is_hearth or not e:HasTag("burnt")) then
            local k=crops[e.prefab]
            if k or e:HasTag("structure") or e:HasTag("fire") or e.prefab=="campfire" or e.prefab=="firepit" then
                local x,z=E.position(e)
                local p=k and e.components and e.components.pickable
                if p and p.transplanted and not seen[e.GUID] and dist2(x,z,home)<=20^2
                    and (ax-x)^2+(az-z)^2<=(E.scan_radius or 20)^2 then
                    seen[e.GUID]=true
                    local inner=dist2(x,z,home)<=144
                    local mature=not p:IsBarren() and p:CanBePicked()
                    add(visible.plants,k)
                    if mature then add(visible.ready,k) end
                    if inner then
                        add(plants,k)
                        if mature then add(ready,k) end
                    end
                    if stock.pending[e.GUID]==k then
                        if mature then add(stock.history.regrown,k);pending[e.GUID]=nil
                        else pending[e.GUID]=k end
                    end
                    if k~="sapling" and p:IsBarren() then
                        add(visible.barren,k)
                        if inner then add(barren,k) end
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
    stock.pending=pending
    visible.target=best
    if not full then return data end
    stock.plants,stock.barren=plants,barren
    data.ready=ready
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
