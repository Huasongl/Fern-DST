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

-- Match the native horticulture spell's area and exclusions. This is a
-- count of candidates only. The spell picks its own targets asynchronously.
function M.garden(G,E,a)
    local x,z=E.position(a)
    local out={candidates=0,fields=0,berries=0,grass=0,other=0,
        settling=(a._jev_trial_ready or 0)>E.now()}
    local exclude={"magicgrowth","player","FX","leif","pickable","stump","withered",
        "barren","INLIMBO","silviculture","tree","winter_tree"}
    local include={"plant","lichen","oceanvine","mushroom_farm","kelp"}
    for _,v in ipairs(G.TheSim:FindEntities(x,0,z,30,nil,exclude,include)) do
        local c=v.components
        local p=c.pickable
        local growing=p and not p:CanBePicked() and not p:IsBarren()
            and ((not p.useexternaltimer and p.task)
                or (p.useexternaltimer and p.regentimerexists and p.regentimerexists(v)))
        if growing or (c.growable and c.growable.magicgrowable)
            or (c.crop and (c.crop.rate or 0)>0)
            or (c.harvestable and v:HasTag("mushroom_farm") and c.harvestable:CanBeHarvested()) then
            local k=v:HasTag("farm_plant") and "fields"
                or v.prefab:match("^berrybush") and "berries" or v.prefab=="grass" and "grass" or "other"
            out[k]=out[k]+1
            out.candidates=out.candidates+1
        end
    end
    return out
end

function M.scan(G,E,a,h,f,safe)
    if a.prefab~="wickerbottom" or not f.near_home then return end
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
            elseif (e.prefab=="tomato_seeds" or e.prefab=="potato_seeds" or e.prefab=="asparagus_seeds"
                    or e.prefab=="pumpkin_seeds" or e.prefab=="garlic_seeds" or e.prefab=="onion_seeds" or e.prefab=="guano")
                 and e.components.inventoryitem and not e.components.inventoryitem.owner then
                table.insert(drops,e)
            end
        end
    end
    -- Observe the cage at night too. Native interactions still require daylight.
    f.bird_trap=trap~=nil
    if trap then
        local t=trap.components.trap
        f.trap_state=t:IsSprung() and "sprung" or (t:IsBaited() and "baited" or "placed")
        f.trap_distance=E.distance(a,trap)
    end
    if not cage then f.cage="absent"; return end
    local bird=cage.components.occupiable:GetOccupant()
    local held=captive(a,cage)
    f.bird_held=held~=nil
    f.cage=not bird and "empty" or (bird:HasTag("bird_mutant") and "mutant" or "occupied")
    f.cage_distance=E.distance(a,cage)
    if not G.TheWorld.state.isday then return end
    local pending={}
    for _,e in ipairs(drops) do
        if E.distance(e,cage)<=4 then
            pending[e.prefab]=true
            if E.distance(a,e)<=8 then offer("birdloot",e,e.prefab) end
        end
    end
    f.bird_drops=pending
    if bird then
        local tr=cage.components.trader
        if not tr or bird:HasTag("bird_mutant") or E.distance(a,cage)>8 then return end
        for _,name in ipairs({"tomato","potato","asparagus","garlic","pumpkin","onion","seeds"}) do
            local v=item(a,name)
            if v and not pending[name.."_seeds"] and (name~="seeds" or E.count(a,name)>8) and tr:WantsToAccept(v,a,1) then
                offer("bird"..name,cage,name)
            end
        end
        return
    end
    if held then
        if E.distance(a,cage)<=8 then offer("birdstore",cage) end
    elseif trap then
        if E.distance(a,trap)>8 then return end
        local t=trap.components.trap
        if t:IsSprung() then offer("birdcheck",trap); f.options[#f.options].cage_guid=cage.GUID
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
    q.subject=e
    q.item=v
    if b.material then q.before=E.count(a,b.material) end
    local A=G.ACTIONS
    if k=="farm_birdset" then
        local x,z=E.position(a)
        return push(a,q,G.BufferedAction(a,nil,A.DROP,v,G.Vector3(x,0,z)))
    elseif k=="farm_birdcheck" then
        q.cage=G.Ents[b.cage_guid]
        return push(a,q,G.BufferedAction(a,e,A.CHECKTRAP))
    elseif k=="farm_birdbait" then return push(a,q,G.BufferedAction(a,e,A.BAIT,v))
    elseif k=="farm_birdstore" then
        local p=captive(a,e)
        if not p then return false,"missing_bird" end
        return push(a,q,G.BufferedAction(a,e,A.STORE,p))
    elseif k=="farm_birdloot" then
        return push(a,q,G.BufferedAction(a,e,A.PICKUP))
    end
    return push(a,q,G.BufferedAction(a,e,A.GIVE,v))
end
-- A successful animation is not proof that a bird was caught or a seed collected.
function M.progress(E,a,q)
    local op,e,mat=q.op,q.subject,q.args.material
    local c=e and e:IsValid() and e.components
    local ok=false
    if op=="farm_birdloot" then
        ok=E.count(a,mat)>q.before
    elseif op=="farm_birdset" then
        local v=q.item
        ok=v and v:IsValid() and v.components.trap and v.components.inventoryitem
            and not v.components.inventoryitem.owner and E.distance(a,v)<=8
    elseif op=="farm_birdbait" then
        ok=c and c.trap and (c.trap:IsBaited() or c.trap:IsSprung())
    elseif op=="farm_birdcheck" then
        local cage=q.cage
        ok=cage and cage:IsValid() and cage.components.occupiable and captive(a,cage)~=nil
    elseif op=="farm_birdstore" then
        ok=c and c.occupiable and c.occupiable:GetOccupant()~=nil
    elseif mat then
        -- Feeding and recovering the crop seed are separate events.
        ok=E.count(a,mat)<q.before
    end
    if ok then return "completed",op end
    return "failed","bird_result_unverified"
end
return M
