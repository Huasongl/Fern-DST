-- Only advertise local native interactions. Re-scan by id on dispatch (F.run).
local M={}
local function item(a,name)
    return a.components.inventory:FindItems(function(i) return i:IsValid() and i.prefab==name end)[1]
end
local function captive(a,cage)
    return a.components.inventory:FindItems(function(i)
        return i:IsValid() and i.components.occupier and not i:HasTag("bird_mutant")
            and cage.components.occupiable:CanOccupy(i)
    end)[1]
end
local function nearby(G,x,z,r)
    return G.TheSim:FindEntities(x,0,z,r,nil,{"INLIMBO","FX","DECOR","NOCLICK"})
end
-- Native magic growth disqualifies a plant from the oversized harvest.
function M.trials(G,E,a)
    if not G.TheSim or not G.TheWorld or not G.TheWorld.state.isday then return false end
    if (a._jev_trial_ready or 0)>E.now() then return false end
    local x,z=E.position(a)
    local n=0
    for _,e in ipairs(G.TheSim:FindEntities(x,0,z,30,{"farm_plant"},{"INLIMBO","FX"})) do
        if not (e.plant_def and e.plant_def.is_randomseed) or e:HasTag("magicgrowth") then return false end
        if E.distance(a,e)<=10 then n=n+1 end
    end
    return n>=2
end

function M.scan(G,E,a,h,f,safe)
    if a.prefab~="wickerbottom" or not f.near_home or not G.TheWorld.state.isday then return end
    local function offer(kind,e,material)
        local code=kind.."_"..e.GUID
        table.insert(f.options,{id=code,action="farm_"..kind,target_guid=e.GUID,material=material})
    end
    if f.plants>=2 and f.untended==0 and f.dry==0 then f.trial_only=M.trials(G,E,a) end
    local cage,trap
    local drops={}
    for _,e in ipairs(nearby(G,h.x,h.z,12)) do
        if safe(e) then
            if e.prefab=="birdcage" and e.components.occupiable then
                if not cage or E.distance(a,e)<E.distance(a,cage) then cage=e end
            elseif e.prefab=="birdtrap" and e.components.trap then
                if not trap or e.components.trap:IsSprung() then trap=e end
            elseif (e.prefab=="tomato_seeds" or e.prefab=="potato_seeds" or e.prefab=="guano")
                 and e.components.inventoryitem and not e.components.inventoryitem.owner then
                table.insert(drops,e)
            end
        end
    end
    if not cage then return end
    local bird=cage.components.occupiable:GetOccupant()
    f.cage=bird and "occupied" or "empty"
    for _,e in ipairs(drops) do
        if E.distance(e,cage)<=4 and E.distance(a,e)<=8 then offer("birdloot",e,e.prefab) end
    end
    if bird then
        local tr=cage.components.trader
        if not tr or bird:HasTag("bird_mutant") or E.distance(a,cage)>8 then return end
        for _,name in ipairs({"tomato","potato","seeds"}) do
            local v=item(a,name)
            if v and (name~="seeds" or E.count(a,name)>8) and tr:WantsToAccept(v,a,1) then
                offer("bird"..name,cage,name)
            end
        end
        return
    end
    local held=captive(a,cage)
    f.bird_held=held~=nil
    f.bird_trap=trap~=nil
    if held then
        if E.distance(a,cage)<=8 then offer("birdstore",cage) end
    elseif trap then
        if E.distance(a,trap)>8 then return end
        local t=trap.components.trap
        if t:IsSprung() then offer("birdcheck",trap)
        elseif not t:IsBaited() and t:AcceptingBait() and E.count(a,"seeds")>1 then
            offer("birdbait",trap,"seeds")
        end
    elseif item(a,"birdtrap") then
        local x,z=E.position(a)
        if E.valid_point(a,x,z,8) then offer("birdset",cage,"birdtrap") end
    end
end
function M.start(G,E,push,a,q)
    local b=q.args
    local e=G.Ents[b.target_guid]
    if not e or not e:IsValid() then return false,"bird_site_changed" end
    local k=q.op
    local v=b.material and item(a,b.material)
    if b.material and k~="farm_birdloot" and not v then return false,"bird_item_missing" end
    local A=G.ACTIONS
    if k=="farm_birdset" then
        local x,z=E.position(a)
        return push(a,q,G.BufferedAction(a,nil,A.DROP,v,G.Vector3(x,0,z)))
    elseif k=="farm_birdcheck" then return push(a,q,G.BufferedAction(a,e,A.CHECKTRAP))
    elseif k=="farm_birdbait" then return push(a,q,G.BufferedAction(a,e,A.BAIT,v))
    elseif k=="farm_birdstore" then
        local p=captive(a,e)
        if not p then return false,"missing_bird" end
        return push(a,q,G.BufferedAction(a,e,A.STORE,p))
    elseif k=="farm_birdloot" then
        q.before=E.count(a,b.material)
        return push(a,q,G.BufferedAction(a,e,A.PICKUP))
    end
    return push(a,q,G.BufferedAction(a,e,A.GIVE,v))
end
return M
