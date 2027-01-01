-- Native actions for the home farmer. The caller re-scans before dispatch.
local M={}
local sources={pond=true,pond_mos=true,pond_cave=true,zx_well=true}
local weeds={weed_forgetmelots=true,weed_tillweed=true,weed_firenettle=true,weed_ivy=true}
local ops={farm_fill=true,farm_weed=true,farm_split=true,farm_gather=true}
M.ops=ops
function M.new(G,E,push,safe,can,radius)
    local C={}
    local A=G.ACTIONS
    local function tool(a,action)
        local t=a.components.inventory:GetEquippedItem(G.EQUIPSLOTS.HANDS)
        if t and t:IsValid() and t.components.tool and t.components.tool:CanDoAction(action)
            and (not t.components.finiteuses or t.components.finiteuses:GetUses()>0) then return t end
    end
    local function fresh(e)
        return sources[e.prefab] and e:HasTag("watersource") and not e.frozen and
            e.components.watersource and e.components.watersource.available
    end
    local function removable(e)
        if e.prefab=="farm_soil_debris" then return e:HasTag("farm_debris") end
        if not weeds[e.prefab] or not e:HasTag("weed") then return false end
        local g=e.components.growable
        local s=g and g:GetCurrentStageData()
        if not s then return false end
        return e.prefab=="weed_forgetmelots" or e.prefab=="weed_tillweed"
            or s.name=="small" or s.name=="med"
    end
    local function workable(e,action)
        local w=e.components.workable
        return w and w:GetWorkAction()==action and w:CanBeWorked()
    end
    local function marked(a,e)
        return e._jev_harvest_owner==a.GUID and e._jev_harvest_kind
            and e.components.inventoryitem and not e.components.inventoryitem.owner and not e:HasTag("INLIMBO")
    end
    -- Listen only to the exact crop being picked or cracked. A nearby dropped
    -- vegetable, a player's giant or an unrelated structure is never a target.
    function C.watch(q,e)
        q.spawned={}
        local function track(_,data)
            if data and data.loot then q.spawned[#q.spawned+1]=data.loot end
        end
        e:ListenForEvent("loot_prefab_spawned",track)
        e:DoTaskInTime(12,function(inst) inst:RemoveEventCallback("loot_prefab_spawned",track) end)
    end
    local function mark(a,item,kind)
        item._jev_harvest_owner=a.GUID
        item._jev_harvest_kind=kind
        item:ListenForEvent("onputininventory",function(i)
            i._jev_harvest_owner=nil
            i._jev_harvest_kind=nil
        end)
    end
    function C.giant(a,q)
        for _,e in ipairs(q.spawned or {}) do
            if safe(e) and e.prefab==q.product and workable(e,A.HAMMER) then
                mark(a,e,"giant")
                return e.GUID
            end
        end
    end
    -- Track intentional trips separately from opportunistic shore refills. Keep
    -- entity references locally, never take crop or pond coordinates from a plan.
    local trips=setmetatable({},{__mode="k"})
    local function trip_state(a,home,report,dry_plant)
        local t=trips[a]
        local now=G.GetTime()
        local charged=can(a)
        local empty=not charged and can(a,true)
        if t and (now>=t.expires or t.world~=G.TheWorld or t.anchor~=home.anchor_id
            or t.slot~=a._jev_companion_slot or not safe(t.plant)
            or (t.item~=empty and t.item~=charged)) then
            trips[a],t=nil,nil
        end
        if empty and dry_plant and report.near_home then
            t={item=empty,world=G.TheWorld,anchor=home.anchor_id,slot=a._jev_companion_slot,
               plant=dry_plant,expires=now+150}
            trips[a]=t
        end
        if t and empty then
            local x,z=E.position(t.plant)
            if t.plant.is_oversized or t.plant:HasTag("farm_plant_killjoy")
                or not t.plant:HasTag("farm_plant")
                or G.TheWorld.components.farming_manager:IsSoilMoistAtPoint(x,0,z) then
                trips[a]=nil
                return
            end
        end
        if t then report.water_trip=charged and "filled" or "empty" end
    end
    local function permit_remote(a,e)
        local w=G.TheWorld.state
        return e.prefab=="pond" and (w.isday or w.isdusk) and not w.isnight and w.season~="winter"
            and not w.israining and #E.threats(a,a._jev_companion_slot)==0
    end
    function C.scan(a,home,plants,report,entities,dry_plant,inside)
        local opts=report.options
        local shovel=tool(a,A.DIG)
        local hammer=tool(a,A.HAMMER)
        trip_state(a,home,report,dry_plant)
        -- An empty can beside a pond is useful even after rain or a trip timeout.
        -- Offer only a live local action, never start or extend a journey here.
        local empty=not can(a) and can(a,true)
        local refill=empty and (report.dry>0 or report.water_trip=="empty")
        local passing=empty and report.has_field and not report.near_home
        local x,z=E.position(a)
        local closest={}
        local function offer(name,e)
            local old=closest[name]
            if not old or E.distance(a,e)<E.distance(a,old) or
                (E.distance(a,e)==E.distance(a,old) and e.GUID<old.GUID) then closest[name]=e end
        end
        for _,e in ipairs(plants) do
            if weeds[e.prefab] and e:HasTag("weed") then
                if removable(e) and workable(e,A.DIG) then
                    if shovel then offer("weed",e) else report.need_shovel=true end
                else report.hazardous_weed=true end
            end
        end
        if refill then report.empty_can=true end
        for _,e in ipairs(entities or G.TheSim:FindEntities(x,0,z,radius,nil,{"INLIMBO","FX","DECOR"})) do
            if (e._jev_harvest_owner or e.prefab=="farm_soil_debris" or (empty and sources[e.prefab])) and safe(e) and E.distance(a,e)<=radius then
                local px,pz=E.position(e)
                local local_site=(px-home.x)^2+(pz-home.z)^2<=121
                if e.prefab=="farm_soil_debris" and removable(e) and workable(e,A.DIG)
                    and inside(px,pz) then
                    if shovel then offer("weed",e) else report.need_shovel=true end
                elseif empty and fresh(e) then
                    if (local_site and report.dry>0 and (e.prefab~="zx_well" or
                        (not G.TheWorld.state.isnight and #E.threats(a,a._jev_companion_slot)==0))) or
                        ((passing or report.water_trip=="empty") and permit_remote(a,e)) then
                        report.empty_can=true
                        offer("fill",e)
                    end
                elseif local_site and marked(a,e) then
                    if e._jev_harvest_kind=="giant" and workable(e,A.HAMMER) then
                        if hammer then offer("split",e) else report.need_hammer=true end
                    elseif e._jev_harvest_kind=="produce" and a.components.inventory:CanAcceptCount(e,1)>0 then
                        offer("gather",e)
                    end
                end
            end
        end
        for _,name in ipairs({"gather","split","weed","fill"}) do
            local e=closest[name]
            if e then
                local option={id=name.."_"..e.GUID,action="farm_"..name,target_guid=e.GUID,product=e.prefab}
                if name=="fill" then option.x,option.z=E.position(e) end
                opts[#opts+1]=option
            end
        end
    end
    function C.start(a,q,e)
        if q.op=="farm_fill" then
            local item=can(a,true)
            if not item or not fresh(e) then return false,"no_fresh_water" end
            q.item=item
            q.before=item.components.finiteuses:GetUses()
            return push(a,q,G.BufferedAction(a,e,A.FILL,item))
        elseif q.op=="farm_gather" then
            if not marked(a,e) or e._jev_harvest_kind~="produce" or a.components.inventory:CanAcceptCount(e,1)<1 then
                return false,"produce_unavailable"
            end
            q.product=e.prefab
            q.before=E.count(a,e.prefab)
            return push(a,q,G.BufferedAction(a,e,A.PICKUP))
        end
        local action=q.op=="farm_weed" and A.DIG or A.HAMMER
        local t=tool(a,action)
        if not t or not workable(e,action) then return false,"farm_tool_needed" end
        if action==A.HAMMER then
            if not marked(a,e) or e._jev_harvest_kind~="giant" then return false,"not_our_harvest" end
            q.crop=e.prefab:match("^([a-z]+)_oversized$")
            if not q.crop then return false,"invalid_giant" end
            C.watch(q,e)
        elseif not removable(e) then return false,"not_safe_weed" end
        return push(a,q,G.BufferedAction(a,e,action,t))
    end
    function C.progress(a,q)
        if q.op=="farm_fill" and q.item:IsValid() and q.item.components.finiteuses:GetUses()>q.before then
            return "completed","water_refilled"
        elseif q.op=="farm_weed" and not G.Ents[q.args.target_guid] then
            return "completed","weed_removed"
        elseif q.op=="farm_split" then
            local n=0
            for _,item in ipairs(q.spawned or {}) do
                if safe(item) and (item.prefab==q.crop or item.prefab==q.crop.."_seeds") then
                    mark(a,item,"produce")
                    n=n+1
                end
            end
            if n>0 then return "completed","giant_split",{count=n} end
        elseif q.op=="farm_gather" and E.count(a,q.product)>q.before then
            return "completed","farm_loot_stored",{prefab=q.product}
        end
        return "failed","farm_care_unverified"
    end
    return C
end
return M
