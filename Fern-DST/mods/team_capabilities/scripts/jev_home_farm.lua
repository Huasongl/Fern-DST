local M = {ops={farm_tend=true,farm_water=true,farm_feed=true,farm_plow=true,farm_till=true, farm_sow=true, farm_pick=true}}
local Breed=require("jev_seed_breeding")
local Care=require("jev_farm_care")
local Grid=require("jev_farm_grid")
M.ops.farm_level=true
local Space=require("jev_layout/space")
local Plots=require("jev_layout/planting/plots")
local BinSave=require("jev_bin_save")
for name in pairs(Care.ops) do M.ops[name]=true end
local crops = {}
for name in ("carrot corn potato tomato asparagus eggplant pumpkin watermelon dragonfruit durian garlic onion pepper pomegranate"):gmatch("%w+") do
    crops[name]=true
end
local function farmer(a,slot)
    return slot and ((a.prefab=="wickerbottom" and slot.id and slot.id:match("^buddy[1-4]$"))
            or (a.prefab=="wilson" and slot.id=="buddy2"))
        and (not a.userid or a.userid=="" or (slot.host_manager==true and a._jev_companion_owner==a.userid))
end
-- Only the native builder event writes this marker. Keep it on the chest,
-- since the managed player is saved separately from companion pawns.
function M.attach_storage(inst)
    local save,load=inst.OnSave,inst.OnLoad
    inst.OnSave=function(chest,data,...)
        if chest._jev_solo_owner then data.jev_solo_owner=chest._jev_solo_owner end
        if save then return save(chest,data,...) end
    end
    inst.OnLoad=function(chest,data,...)
        if data and type(data.jev_solo_owner)=="string" and data.jev_solo_owner~="" then
            chest._jev_solo_owner=data.jev_solo_owner
        end
        if load then return load(chest,data,...) end
    end
end
local function number(v)
    return type(v)=="number" and v==v and math.abs(v)<100000
end
local function safe(e)
    return e and e:IsValid() and not e:HasTag("INLIMBO") and not e:HasTag("fire")
        and not (e.components.burnable and e.components.burnable:IsBurning())
end
local function mature(e)
    local c=e.components
    local product=e.plant_def and e.plant_def.product
    local stage=c.growable and c.growable:GetCurrentStageData()
    if crops[product] and e.prefab=="farm_plant_"..product and e:HasTag("farm_plant")
       and stage and stage.name=="full"
       and c.pickable and c.pickable:CanBePicked() and not c.pickable:IsStuck()
       and c.pickable.caninteractwith~=false then return e.is_oversized and e.plant_def.product_oversized or product end
end
-- Rotate two 4+4+2 bands to face the shared edge. Distances >= 1.26,
-- including across that edge. The native till and site checks still apply.
function M.paired_points(c,other)
    local dx,dz=other.x-c.x,other.z-c.z
    if dx*dx+dz*dz~=16 or dx*dz~=0 then return end
    local points={}
    for _,depth in ipairs({-1.3,0,1.3}) do
        local edge=depth>0
        for _,along in ipairs(edge and {-.63,.63} or {-1.89,-.63,.63,1.89}) do
            points[#points+1]={x=c.x+(dx*depth+math.abs(dz)*along)/4,
                              z=c.z+(dz*depth+math.abs(dx)*along)/4,
                              crop=edge and "garlic" or (along<0 and "potato" or "pumpkin")}
        end
    end
    return points
end

function M.new(G,E,push)
    local F={ops=M.ops}
    local radius=math.min(8,E.scan_radius or 8)
    -- Keep entity identity even outside the scan radius. Never resolve a
    -- destroyed chest by proximity or by a recycled numeric GUID.
    local function valid_bin(e)
        return e and e:IsValid() and e.prefab=="treasurechest" and G.Ents[e.GUID]==e
            and e.components.container~=nil and not e:HasTag("burnt")
    end
    local function actor_bins(a)
        if not valid_bin(a._jev_seed_bin) then a._jev_seed_bin=nil end
        if not valid_bin(a._jev_supplies_bin) or a._jev_supplies_bin==a._jev_seed_bin then
            a._jev_supplies_bin=nil
        end
        return a._jev_seed_bin,a._jev_supplies_bin
    end
    local function solo(a,slot)
        return slot and slot.id=="buddy1" and slot.host_manager==true and a.prefab=="wendy"
            and a.userid and a.userid~="" and a._jev_companion_owner==a.userid
            and E.is_host_manager and E.is_host_manager(a)
    end
    local function can_farm(a,slot)
        return farmer(a,slot) or (solo(a,slot) and slot.solo_host and slot.solo_host())
    end
    local function at_home(e,home,limit)
        if not home or not number(home.x) or not number(home.z) then return false end
        local x,z=E.position(e)
        return (x-home.x)^2+(z-home.z)^2<=limit*limit
    end
    local function visible_bin(a,e)
        return safe(e) and E.distance(a,e)<=radius and e.GUID or nil
    end
    -- Resolve only the Wilson or Wickerbottom companion belonging to this managed Wendy.
    -- A random chest, another owner's camp or a human player must never qualify.
    local function duo_manager(a)
        local s=a._jev_companion_slot
        if not farmer(a,s) or s.host_manager or not s.camp_manager or (a.prefab~="wilson" and a.prefab~="wickerbottom") then return end
        local host=s.camp_manager()
        if host and host~=a and host.userid==a._jev_companion_owner
            and solo(host,host._jev_companion_slot) then return host end
    end
    local function duo_supplies(a,entities)
        local host=duo_manager(a)
        local home=host and host._jev_companion_places and host._jev_companion_places.home
        if not home or not at_home(a,home,8) then return end
        local best
        for _,e in ipairs(entities or {}) do
            if e._jev_solo_owner==host.userid and valid_bin(e) and at_home(e,home,10)
               and visible_bin(a,e) and (not best or e.GUID<best) then best=e.GUID end
        end
        return best
    end
    function F.can_mark_bin(a)
        -- Plant access does not grant another slot custody of the team's bins.
        local slot=a._jev_companion_slot
        return (slot and slot.id=="buddy2" and farmer(a,slot)) or solo(a,slot)
    end
    function F.mark_bin(a,item,new_build)
        local slot=a._jev_companion_slot
        if not F.can_mark_bin(a) or not valid_bin(item) then return end
        local seed,supplies=actor_bins(a)
        if solo(a,slot) then
            local home=a._jev_companion_places and a._jev_companion_places.home
            if (not supplies or new_build==true) and not item._jev_solo_owner and at_home(item,home,10) then
                item._jev_solo_owner=a.userid
                a._jev_supplies_bin=supplies or item
                a._jev_solo_bins=a._jev_solo_bins or {}
                a._jev_solo_bins[item.GUID]=item
            end
            return
        end
        local host=duo_manager(a)
        local h=host and host._jev_companion_places and host._jev_companion_places.home
        if new_build and h and at_home(item,h,10) and not item._jev_solo_owner and not item._jev_bin_owner then
            F.mark_bin(host,item,true)
            if item._jev_solo_owner==host.userid then return end
        end
        if item==seed or item==supplies then return end
        -- A replacement fills only the vacant role. Never relabel the survivor.
        if not supplies and slot.camp_manager then
            a._jev_supplies_bin=item
            item._jev_bin_owner=a._jev_companion_owner
        elseif not seed then
            a._jev_seed_bin=item
            if a._jev_companion_created_for then item._jev_bin_owner=a._jev_companion_created_for end
        elseif not supplies then
            a._jev_supplies_bin=item
            if a._jev_companion_created_for then item._jev_bin_owner=a._jev_companion_created_for end
        end
    end
    local GARDEN_COUNTERS={
        "farm_tend","farm_water","farm_feed","care_day",
        "farm_birdstore","farm_birdcheck","farm_birdset","farm_birdbait",
        "farm_birdtomato","farm_birdasparagus","farm_birdpumpkin",
        "farm_birdpotato","farm_birdgarlic","farm_birdonion",
    }
    local function copy_counts(src)
        local out={}
        if type(src)~="table" then return out end
        for k,v in pairs(src) do
            if type(k)=="string" and number(v) and v>0 and v%1==0 then out[k]=v end
        end
        return out
    end
    -- Persist only observations, never action IDs or entity references.
    local function copy_plots(src)
        if type(src)~="table" then return end
        local out={}
        for _,p in ipairs(src) do
            if #out>=24 then break end
            if type(p)=="table" and number(p.x) and number(p.z) and type(p.cells)=="table" then
                local row={x=p.x,z=p.z,day=number(p.day) and p.day or nil,cells={}}
                for _,v in ipairs(p.cells) do
                    if type(v)=="string" and #v<=80 and #row.cells<20 then table.insert(row.cells,v) end
                end
                for _,k in ipairs({"dry_cells","tend_cells","clear_cells"}) do
                    if type(p[k])=="table" then
                        row[k]={}
                        for _,v in ipairs(p[k]) do
                            if number(v) and v%1==0 and v>=1 and v<=9 and #row[k]<9 then
                                table.insert(row[k],v)
                            end
                        end
                    end
                end
                table.insert(out,row)
            end
        end
        return out
    end
    local function garden_keeper_ok(a,owner_userid)
        return type(owner_userid)=="string" and owner_userid~=""
            and type(a)=="table" and a.IsValid and a:IsValid()
            and (a.prefab=="wickerbottom" or a.prefab=="wilson")
            and (not a.userid or a.userid=="")
            and a._jev_companion_id=="buddy2"
            and a._jev_companion_created_for==owner_userid
            and (not a._jev_companion_owner or a._jev_companion_owner==owner_userid)
    end
    local function pack_garden(a,owner_userid)
        if not garden_keeper_ok(a,owner_userid) then return nil end
        local r=a._jev_garden_record
        local home=a._jev_companion_places and a._jev_companion_places.home
        local hx=(home and number(home.x)) and home.x or a._jev_garden_home_x
        local hz=(home and number(home.z)) and home.z or a._jev_garden_home_z
        if type(r)~="table" or not (number(hx) and number(hz)) then
            local saved=a._jev_garden_saved
            if type(saved)=="table" and saved.owner==owner_userid
                and number(saved.home_x) and number(saved.home_z) and type(saved.record)=="table" then
                r,hx,hz=saved.record,saved.home_x,saved.home_z
            else
                return nil
            end
        end
        local counters={}
        for _,k in ipairs(GARDEN_COUNTERS) do
            local v=r[k]
            if number(v) and v>0 and v%1==0 then counters[k]=v end
        end
        local last_seen={last_plots=copy_plots(r.last_plots)}
        for _,k in ipairs({"last_seen_day","last_seen_fields","last_seen_plants","last_seen_ripe"}) do
            local v=r[k]
            if number(v) and v>=0 and v%1==0 then last_seen[k]=v end
        end
        if type(r.last_seen_counts)=="table" then last_seen.last_seen_counts=copy_counts(r.last_seen_counts) end
        if r.last_seen_cage=="empty" or r.last_seen_cage=="occupied" or r.last_seen_cage=="mutant" then
            last_seen.last_seen_cage=r.last_seen_cage
        end
        return {
            version=1,
            home_x=hx,
            home_z=hz,
            sown=copy_counts(r.sown),
            harvest=copy_counts(r.harvest),
            seed_loot=copy_counts(r.seed_loot),
            replanted=copy_counts(r.replanted),
            specialty_sown=copy_counts(r.specialty_sown),
            counters=counters,
            last_seen=last_seen,
        }
    end
    local function restore_garden(a,owner_userid,saved)
        if not garden_keeper_ok(a,owner_userid) or type(saved)~="table"
            or saved.version~=1 or not (number(saved.home_x) and number(saved.home_z)) then
            return
        end
        local rec={
            sown=copy_counts(saved.sown),
            harvest=copy_counts(saved.harvest),
            seed_loot=copy_counts(saved.seed_loot),
            replanted=copy_counts(saved.replanted),
            specialty_sown=copy_counts(saved.specialty_sown),
            restored_from_save=true,
        }
        if type(saved.counters)=="table" then
            for _,k in ipairs(GARDEN_COUNTERS) do
                local v=saved.counters[k]
                if number(v) and v>0 and v%1==0 then rec[k]=v end
            end
        end
        if type(saved.last_seen)=="table" then
            for _,k in ipairs({"last_seen_day","last_seen_fields","last_seen_plants","last_seen_ripe"}) do
                local v=saved.last_seen[k]
                if number(v) and v>=0 and v%1==0 then rec[k]=v end
            end
            if type(saved.last_seen.last_seen_counts)=="table" then
                rec.last_seen_counts=copy_counts(saved.last_seen.last_seen_counts)
            end
            rec.last_plots=copy_plots(saved.last_seen.last_plots)
            local cage=saved.last_seen.last_seen_cage
            if cage=="empty" or cage=="occupied" or cage=="mutant" then rec.last_seen_cage=cage end
        end
        a._jev_garden_saved={owner=owner_userid,home_x=saved.home_x,home_z=saved.home_z,record=rec}
    end
    function F.save_bins(a,owner_userid)
        local data,refs=BinSave.save(a,owner_userid)
        local garden=pack_garden(a,owner_userid)
        if garden then
            if not data then data,refs={version=1,owner=owner_userid},{} end
            data.garden=garden
        end
        return data,refs
    end
    function F.load_bins(a,owner_userid,data,newents)
        local restored=BinSave.load(G,E,a,owner_userid,data,newents)
        if type(data)=="table" and data.version==1 and data.owner==owner_userid and type(data.garden)=="table" then
            restore_garden(a,owner_userid,data.garden)
        end
        return restored
    end
    if type(E)=="table" then E._home_farm=F end
    -- Only publish the manager's actual tagged supplies bin, never a nearby lookalike.
    function F.shared_storage(a,entities)
        local slot=a._jev_companion_slot
        local owner=a._jev_companion_owner
        if solo(a,slot) and not E.dead(a) then
            local home=a._jev_companion_places and a._jev_companion_places.home
            local near=at_home(a,home,8)
            local _,bin=actor_bins(a)
            local known=a._jev_solo_bins or {}
            a._jev_solo_bins=known
            if bin then known[bin.GUID]=bin end
            if near then
                for _,e in ipairs(entities or {}) do
                    if e._jev_solo_owner==owner and valid_bin(e) and at_home(e,home,10) then
                        known[e.GUID]=e
                    end
                end
            end
            local ids,count={},0
            local primary
            for guid,e in pairs(known) do
                if valid_bin(e) and e._jev_solo_owner==owner and at_home(e,home,10) then
                    count=count+1
                    if not primary or guid<primary.GUID then primary=e end
                    if near and visible_bin(a,e) then ids[#ids+1]=guid end
                else known[guid]=nil end
            end
            table.sort(ids)
            a._jev_supplies_bin=primary
            return {team_storage=true,shared_supplies=true,solo_storage=true,near_home=near,
                    has_seed_bin=false,has_supplies_bin=count>0,supplies_bin=ids[1],
                    supplies_bins=ids,solo_bin_count=count}
        end
        if slot and slot.id=="buddy2" and not E.dead(a) then
            local shared=duo_supplies(a,entities)
            if shared then return {team_storage=true,shared_supplies=true,has_supplies_bin=true,
                supplies_bin=shared,near_home=true} end
        end
        if not slot or not slot.camp_manager or slot.id=="buddy2" or not owner or owner=="" then return end
        local manager=slot.camp_manager()
        if not manager or manager._jev_companion_owner~=owner or not farmer(manager,manager._jev_companion_slot)
            or E.dead(manager) or E.dead(a) then return end
        local _,bin=actor_bins(manager)
        local home=manager._jev_companion_places and manager._jev_companion_places.home
        if not bin or bin._jev_bin_owner~=owner or not visible_bin(a,bin)
            or not home or not number(home.x) or not number(home.z) then return end
        local x,z=E.position(a)
        local bx,bz=E.position(bin)
        if (x-home.x)^2+(z-home.z)^2>64 or (bx-home.x)^2+(bz-home.z)^2>100 then return end
        return {team_storage=true,shared_supplies=true,has_supplies_bin=true,
                supplies_bin=bin.GUID,near_home=true}
    end
    local function find(x,z,prefab)
        for _,e in ipairs(G.TheSim:FindEntities(x,0,z,.35,nil,{"INLIMBO","FX","DECOR"})) do
            if safe(e) and e.prefab==prefab and (prefab~="farm_soil" or (e:HasTag("soil") and not e:HasTag("NOCLICK") and not e:HasTag("NOBLOCK"))) then return e.GUID end
        end
    end
    local fertilizers={spoiled_food=true,poop=true,guano=true,compost=true,glommerfuel=true,spoiled_fish=true,
        spoiled_fish_small=true,rottenegg=true,fertilizer=true,soil_amender=true,soil_amender_fermented=true}
    local function can(a,empty)
        local inv=a.components.inventory
        local function ok(i)
            return i and i:IsValid() and i:HasTag("wateringcan") and i.components.wateryprotection
                and i.components.finiteuses and ((empty and i.components.fillable and i.components.finiteuses:GetUses()==0) or (not empty and i.components.finiteuses:GetUses()>0))
        end
        local held=inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)
        return ok(held) and held or inv:FindItems(ok)[1]
    end
    -- The pour state uses the hand symbol supplied by the equipped can.
    -- Passing an inventory item to the action alone can leave the old tool visible.
    local function hold_can(inv,item)
        local slot=G.EQUIPSLOTS.HANDS
        local held=inv:GetEquippedItem(slot)
        if held==item then return true end
        local body=G.EQUIPSLOTS.BODY and inv:GetEquippedItem(G.EQUIPSLOTS.BODY)
        if body and body:HasTag("heavy") then return false end
        if held and (held.prefab=="torch" or held.prefab=="lantern" or held:HasTag("light")
            or (held.components.inventoryitem and not held.components.inventoryitem.cangoincontainer)) then
            return false
        end
        local eq=item.components.equippable
        if not eq or eq.equipslot~=slot then return false end
        inv:Equip(item)
        return inv:GetEquippedItem(slot)==item
    end
    local care=Care.new(G,E,push,safe,can,radius)
    local function soil_at(x,z)
        local m=G.TheWorld.components.farming_manager
        local i,j=G.TheWorld.Map:GetTileCoordsAtPoint(x,0,z)
        return {m:GetTileNutrients(i,j)},m:IsSoilMoistAtPoint(x,0,z)
    end
    function F.start(a,q)
        local slot=a._jev_companion_slot
        if not can_farm(a,slot) or E.dead(a) then return false,"farmer_only" end
        local b=q.args or {}
        local inv=a.components.inventory
        if q.op:match("^farm_bird") then return Breed.start(G,E,push,a,q) end
        if q.op=="farm_plow" then
            local item=inv:FindItems(function(i) return i:IsValid() and i.prefab=="farm_plow_item" and i.components.deployable end)[1]
            if not item or not E.valid_point(a,b.x,b.z,radius) then return false,"no_plow_or_site" end
            local h=(a._jev_companion_places or {}).home
            if not h or not Space.fit(Space.read(G,E,h),b.x,b.z,"field") then return false,"plow_site_changed" end
            local pt=G.Vector3(b.x,0,b.z)
            if not item.components.deployable:CanDeploy(pt,nil,a) then return false,"plow_site_changed" end
            q.fx,q.fz=b.x,b.z
            q.before=E.count(a,"farm_plow_item")
            local act=G.BufferedAction(a,nil,G.ACTIONS.DEPLOY,item,pt)
            act:AddSuccessAction(function()
                -- The plow starts its timer after drill_pre animover, which stalls
                -- when the only player is spectating out of activation range.
                local id=find(b.x,b.z,"farm_plow")
                local drill=id and G.Ents[id]
                if drill and drill.entity then
                    drill.entity:SetCanSleep(false)
                    drill:DoTaskInTime(50,function(inst) if inst:IsValid() then inst.entity:SetCanSleep(true) end end)
                end
            end)
            return push(a,q,act)
        end
        if q.op=="farm_till" then
            if not number(b.x) or not number(b.z) or not E.valid_point(a,b.x,b.z,radius)
                or not G.TheWorld.Map:CanTillSoilAtPoint(b.x,0,b.z,false)
                or find(b.x,b.z,"farm_soil") then return false,"bad_plot" end
            local hoe=inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)
            if not hoe or not hoe:IsValid() or not hoe.components.farmtiller
                or (hoe.components.finiteuses and hoe.components.finiteuses:GetUses()<=0) then
                return false,"equip_hoe"
            end
            q.fx,q.fz=b.x,b.z
            return push(a,q,G.BufferedAction(a,nil,G.ACTIONS.TILL,hoe,G.Vector3(b.x,0,b.z)))
        end
        local id=b.target_guid
        if type(id)~="number" or not (id>=1 and id<=9007199254740991 and id%1==0) then
            return false,"bad_guid"
        end
        local e=G.Ents[id]
        if not safe(e) or E.distance(a,e)>radius then return false,"invalid_target" end
        q.fx,q.fz=E.position(e)
        if q.op=="farm_level" then
            return Grid.start(G,a,q,e,push,function(doer,target)
                if doer~=a or target~=e or E.dead(a) or E.distance(a,e)>3 then return false end
                local latest=F.scan(a)
                for _,v in ipairs(latest and latest.options or {}) do
                    if v.action=="farm_level" and v.target_guid==e.GUID then return true end
                end
                return false
            end)
        end
        if Care.ops[q.op] then return care.start(a,q,e) end
        if q.op=="farm_tend" then
            if not e:HasTag("tendable_farmplant") then return false,"already_tended" end
            return push(a,q,G.BufferedAction(a,e,G.ACTIONS.INTERACT_WITH))
        elseif q.op=="farm_water" then
            local item=can(a)
            local _,wet=soil_at(q.fx,q.fz)
            if not item or wet then return false,"water_unneeded_or_empty" end
            if not hold_can(inv,item) then return false,"item_not_equippable" end
            local pour=G.BufferedAction(a,nil,G.ACTIONS.POUR_WATER_GROUNDTILE,item,G.Vector3(q.fx,0,q.fz))
            pour.validfn=function()
                return item:IsValid() and inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)==item
                    and item.components.finiteuses:GetUses()>0
            end
            return push(a,q,pour)
        elseif q.op=="farm_feed" then
            local item=inv:FindItems(function(i) return i.prefab==b.material and fertilizers[i.prefab] and i.components.deployable end)[1]
            local pt=G.Vector3(q.fx,0,q.fz)
            if not item or not item.components.deployable:CanDeploy(pt,nil,a) then return false,"no_fertilizer_or_site" end
            q.before=soil_at(q.fx,q.fz)
            return push(a,q,G.BufferedAction(a,nil,G.ACTIONS.DEPLOY,item,pt))
        end
        if q.op=="farm_sow" then
            if e.prefab~="farm_soil" or not e:HasTag("soil") or e:HasTag("NOCLICK") or e:HasTag("NOBLOCK") then return false,"soil_required" end
            local crop=type(b.seed)=="string" and b.seed:match("^([a-z]+)_seeds$")
            if not crops[crop] and b.seed~="seeds" then return false,"seed_required" end
            local item=inv:FindItems(function(i)
                return i:IsValid() and i.prefab==b.seed and i.components.farmplantable~=nil
            end)[1]
            if not item then return false,"missing_seed" end
            q.plant="farm_plant_"..(crop or "randomseed")
            q.before=E.count(a,b.seed)
            return push(a,q,G.BufferedAction(a,e,G.ACTIONS.PLANTSOIL,item))
        elseif q.op=="farm_pick" then
            q.product=mature(e)
            if not q.product then return false,"not_ripe_normal_crop" end
            if e.is_oversized then care.watch(q,e) end
            q.before=E.count(a,q.product)
            return push(a,q,G.BufferedAction(a,e,G.ACTIONS.PICK))
        end
        return false,"unknown_farm_op"
    end
    local function verify(a,q)
        if q.native_failure then return "failed",q.native_failure end
        if not q.native_succeeded then return end
        if q.op:match("^farm_bird") then
            return Breed.progress(E,a,q)
        end
        if q.op=="farm_level" then
            if q.level_action and q.level_action.jev_levelled and not Grid.mound(G.Ents[q.args.target_guid]) then
                return "completed","mound_levelled"
            end
            return "failed","level_unverified"
        end
        if Care.ops[q.op] then return care.progress(a,q) end
        if q.op=="farm_tend" then
            local e=G.Ents[q.args.target_guid]
            if safe(e) and not e:HasTag("tendable_farmplant") then return "completed","tended" end
        elseif q.op=="farm_water" or q.op=="farm_feed" then
            local n,wet=soil_at(q.fx,q.fz)
            if q.op=="farm_water" and wet then return "completed","watered" end
            if q.op=="farm_feed" then
                for i=1,3 do if n[i]>q.before[i] then return "completed","fertilized_soil" end end
            end
        end
        if q.op=="farm_plow" then
            if E.count(a,"farm_plow_item")<q.before and (find(q.fx,q.fz,"farm_plow") or
                G.TheWorld.Map:GetTileAtPoint(q.fx,0,q.fz)==G.WORLD_TILES.FARMING_SOIL) then
                return "completed","plow_deployed"
            end
            return "failed","recheck_plow"
        end
        if q.op=="farm_till" then
            local id=find(q.fx,q.fz,"farm_soil")
            if id then return "completed","tilled",{target_guid=id} end
        elseif q.op=="farm_sow" then
            local id=find(q.fx,q.fz,q.plant)
            if id and E.count(a,q.args.seed)<q.before then
                return "completed","sown",{target_guid=id}
            end
        elseif q.op=="farm_pick" and E.count(a,q.product)>q.before then
            return "completed","produce_in_inventory",{prefab=q.product}
        end
        if q.op=="farm_pick" and q.spawned then
            local uid=care.giant(a,q)
            if uid then return "completed","giant_on_ground",{prefab=q.product,target_guid=uid} end
        end
        -- Native success alone does not prove loot reached the inventory.
        -- A failed verification requires a fresh observation, never blind replay.
        return "failed","reobserve_plot_and_inventory"
    end
    -- Same-world, same-camp evidence. Survives reload of the surviving save branch,
    -- never carries into a new world, rolled-back future, or relocated camp.
    local function record(a)
        local home=a._jev_companion_places and a._jev_companion_places.home
        if not home or not home.anchor_id then return end
        if a._jev_garden_anchor~=home.anchor_id then
            a._jev_garden_anchor=home.anchor_id
            local saved=a._jev_garden_saved
            local owner=a._jev_companion_created_for or a._jev_companion_owner
            if type(saved)=="table" and number(home.x) and number(home.z)
                and (not owner or saved.owner==owner)
                and (home.x-saved.home_x)^2+(home.z-saved.home_z)^2<=16 then
                a._jev_garden_record=saved.record
                a._jev_garden_saved=nil
            else
                a._jev_garden_record={sown={},harvest={},seed_loot={},replanted={},specialty_sown={}}
                a._jev_garden_saved=nil
            end
        end
        if number(home.x) and number(home.z) then
            a._jev_garden_home_x,a._jev_garden_home_z=home.x,home.z
        end
        return a._jev_garden_record
    end
    function F.progress(a,q)
        local state,reason,data=verify(a,q)
        if state=="completed" and not q.recorded then
            local r=record(a)
            if r then
                q.recorded=true
                local function add(t,k) if k then t[k]=(t[k] or 0)+1 end end
                if q.op=="farm_sow" then
                    local seed=q.args.seed
                    add(r.sown,seed)
                    local crop=seed and seed:match("^([a-z]+)_seeds$")
                    if crop and crops[crop] then
                        r.specialty_sown=r.specialty_sown or {}
                        add(r.specialty_sown,seed)
                    end
                    if crop and (r.seed_loot[seed] or r.harvest[crop]) then add(r.replanted,seed) end
                elseif (q.op=="farm_pick" and reason=="produce_in_inventory") or q.op=="farm_gather" then
                    if crops[q.product] then add(r.harvest,q.product) end
                elseif q.op=="farm_birdstore" or q.op=="farm_birdcheck" or q.op=="farm_birdset"
                    or q.op=="farm_birdbait" or q.op=="farm_birdtomato" or q.op=="farm_birdasparagus"
                    or q.op=="farm_birdpumpkin" or q.op=="farm_birdpotato" or q.op=="farm_birdgarlic" or q.op=="farm_birdonion" then
                    add(r,q.op)
                elseif q.op=="farm_birdloot" and q.args.material:match("_seeds$") then
                    add(r.seed_loot,q.args.material)
                elseif q.op=="farm_tend" or q.op=="farm_water" or q.op=="farm_feed" then
                    add(r,q.op)
                end
            end
        end
        return state,reason,data
    end
    -- Only use existing farmland at this team's actual home. Never accept model coordinates.
    local function area(a)
        local slot=a._jev_companion_slot
        if not can_farm(a,slot) or E.dead(a) then return end
        local book=a._jev_companion_places
        local home=book and book.home
        if not home or not number(home.x) or not number(home.z) then return end
        local anchor=book.rows and book.rows[home.anchor_id]
        if not anchor or anchor.invalid or not G.Ents[anchor.guid] or not G.Ents[anchor.guid]:IsValid() then return end
        for _,p in ipairs(G.AllPlayers or {}) do
            if not p._jev_companion_slot and p.userid and p.userid~="" and p.userid~=a._jev_companion_created_for then return end
        end
        if not G.WORLD_TILES or not G.WORLD_TILES.FARMING_SOIL then return end
        return function(x,z)
            -- Claim a whole tile by its centre, just like field_centres below.
            -- Range and native action checks still apply to the actual point.
            local map=G.TheWorld.Map
            if not E.valid_point(a,x,z,radius) or map:GetTileAtPoint(x,0,z)~=G.WORLD_TILES.FARMING_SOIL then return false end
            local cx,_,cz=map:GetTileCenterPoint(x,0,z)
            return number(cx) and number(cz) and (cx-home.x)^2+(cz-home.z)^2<=100
        end,home
    end
    local function scan(a,entities)
        local inside,home=area(a)
        if not inside then return end
        local ax,az=E.position(a)
        local inv=a.components.inventory
        local hoe=inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)
        local can_till=hoe and hoe:IsValid() and hoe.components.farmtiller~=nil
        local seeds={}
        for _,item in ipairs(inv:FindItems(function(i) return i:IsValid() and i.components.farmplantable~=nil end)) do
            if item.prefab=="seeds" or crops[item.prefab:match("^([a-z]+)_seeds$")] then seeds[item.prefab]=true end
        end
        local picks,soil,opts,plants={},{},{},{}
        local visitors={}
        local m=G.TheWorld.Map
        local has_field,plowing=false,false
        local fields=0
        local tx,_,tz=m:GetTileCenterPoint(home.x,0,home.z)
        local field_centres={}
        local candidate,best
        local sites={}
        local plow=inv:FindItems(function(i) return i:IsValid() and i.prefab=="farm_plow_item" and i.components.deployable end)[1]
        local near=(home.x-ax)^2+(home.z-az)^2<=64
        local layout=near and plow and Space.read(G,E,home,entities)
        if number(tx) and number(tz) then
            for x=tx-12,tx+12,4 do for z=tz-12,tz+12,4 do
                local d=(x-home.x)^2+(z-home.z)^2
                if d<=100 then
                    local tile=m:GetTileAtPoint(x,0,z)
                    if tile==G.WORLD_TILES.FARMING_SOIL then
                        has_field=true;fields=fields+1
                        field_centres[#field_centres+1]={x=x,z=z}
                    elseif layout and d>=16 and d<=100
                       and (tile==G.WORLD_TILES.GRASS or tile==G.WORLD_TILES.SAVANNA or tile==G.WORLD_TILES.FOREST or tile==G.WORLD_TILES.DECIDUOUS)
                       and E.valid_point(a,x,z,radius) then
                        local score=Plots.score(layout,x,z,m)
                        if score and plow.components.deployable:CanDeploy(G.Vector3(x,0,z),nil,a) then
                            sites[#sites+1]={x=x,z=z,score=score}
                        end
                    end
                end
            end end
        end
        for _,e in ipairs(G.TheSim:FindEntities(home.x,0,home.z,11,nil,{"INLIMBO","FX","DECOR"})) do
            if e.prefab=="farm_plow" then plowing=true;break end
        end
        for _,site in ipairs(sites) do
            local score=site.score
            if fields==1 and M.paired_points(field_centres[1],site) then score=score+10000 end
            if not best or score>best then
                best=score
                candidate={id="plow_"..math.floor(site.x).."_"..math.floor(site.z),action="farm_plow",x=site.x,z=site.z}
            end
        end
        if plowing or not G.TheWorld.state.isday then candidate=nil end
        local field_entities=entities or G.TheSim:FindEntities(ax,0,az,radius,nil,{"INLIMBO","FX","DECOR"})
        for _,e in ipairs(field_entities) do
            -- Mobile helpers are current sightings only, never fixed map POIs.
            if (e.prefab=="friendlyfruitfly" or e.prefab=="lordfruitfly" or e.prefab=="fruitfly"
                or e.prefab=="glommer" or e.prefab=="fruitflyfruit") and safe(e) and #visitors<8 then
                local vx,vz=E.position(e)
                visitors[#visitors+1]={prefab=e.prefab,x=vx,z=vz,guid=e.GUID}
            end
            if safe(e) and (e.prefab=="farm_soil" or e:HasTag("farm_plant")) then
                local x,z=E.position(e)
                if inside(x,z) then
                    local crop=mature(e)
                    if crop then
                        picks[#picks+1]={id="pick_"..e.GUID,action="farm_pick",product=crop,target_guid=e.GUID}
                    elseif e:HasTag("farm_plant") then
                        plants[#plants+1]=e
                    elseif e.prefab=="farm_soil" and e:HasTag("soil") and not e:HasTag("NOCLICK") and not e:HasTag("NOBLOCK") then
                        soil[#soil+1]=e.GUID
                    end
                end
            end
        end
        table.sort(picks,function(u,v) return u.target_guid<v.target_guid end)
        table.sort(soil)
        for i=1,math.min(#picks,6) do opts[#opts+1]=picks[i] end
        -- Report a single tile. Never pool nutrients across adjacent fields.
        table.sort(plants,function(a,b) return a.GUID<b.GUID end)
        local tile
        local bins={}
        local function bucket(e)
            local x,z=E.position(e)
            local i,j=m:GetTileCoordsAtPoint(x,0,z)
            local k=i.."_"..j
            if not bins[k] then bins[k]={id=k,count=0,dirty=0} end
            return bins[k]
        end
        -- Harvestable plants still occupy their tile until actually picked.
        for _,p in ipairs(picks) do
            local e=G.Ents[p.target_guid]
            if e then local b=bucket(e);b.count=b.count+1 end
        end
        local tending,dry,total=0,0,0
        local dry_plant
        for _,e in ipairs(plants) do
            local b=bucket(e)
            b.count=b.count+1
            local x,z=E.position(e)
            local _,wet=soil_at(x,z)
            local def=e.plant_def
            if not def or not (crops[def.product] or def.is_randomseed) or e:HasTag("farm_plant_killjoy") then
                b.dirty=b.dirty+1
            elseif not e.is_oversized then
                total=total+1
                if not wet then
                    dry=dry+1
                    if not dry_plant or E.distance(a,e)<E.distance(a,dry_plant) then dry_plant=e end
                end
                if e:HasTag("tendable_farmplant") then tending=tending+1 end
            end
        end
        local seed,supplies=actor_bins(a)
        local report={site_blocked=(near and plow and not candidate and not plowing and G.TheWorld.state.isday and fields==0) or false,fields=fields,plants=total,untended=tending,dry=dry,
                      seed_bin=visible_bin(a,seed),supplies_bin=visible_bin(a,supplies),
                      team_storage=a._jev_companion_slot.camp_manager~=nil,
                      has_seed_bin=seed~=nil,has_supplies_bin=supplies~=nil,
                      has_field=has_field,near_home=near,plowing=plowing,hoe_equipped=can_till or false,options=opts}
        local slot=a._jev_companion_slot
        if slot.id=="buddy2" and slot.host_manager and slot.solo_host and slot.solo_host()
                and a.prefab=="wickerbottom" and a.userid and a.userid==a._jev_companion_owner
                and supplies and supplies._jev_bin_owner==a.userid and at_home(supplies,home,10)
                and near and report.supplies_bin and E.is_host_manager(a) then
            report.solo_keeper=true
        end
        -- Preserve the authoritative set of owner-built chests when fields are visible.
        if solo(a,a._jev_companion_slot) then
            local storage=F.shared_storage(a,entities)
            report.supplies_bin=nil
            for k,v in pairs(storage or {}) do report[k]=v end
        end
        local shared=duo_supplies(a,entities)
        if shared then
            report.supplies_bin=shared
            report.has_supplies_bin=true
            report.shared_supplies=true
        end
        local checks={}
        for _,e in ipairs(plants) do
            local crop=e.plant_def and e.plant_def.product
            if crops[crop] and not e.is_oversized and #checks<20 then
                local family=0
                for _,other in ipairs(plants) do
                    if other.plant_def and other.plant_def.product==crop and not other:HasTag("farm_plant_killjoy")
                            and E.distance(e,other)<=4 then family=family+1 end
                end
                for _,p in ipairs(picks) do
                    local other=G.Ents[p.target_guid]
                    if other and p.product==crop and E.distance(e,other)<=4 then family=family+1 end
                end
                local stress=e.components.farmplantstress
                local px,pz=E.position(e)
                local cx,_,cz=m:GetTileCenterPoint(px,0,pz)
                local _,wet=soil_at(px,pz)
                checks[#checks+1]={guid=e.GUID,crop=crop,family=family,plants=bucket(e).count,
                    tile_x=cx,tile_z=cz,cell=Grid.cell(px-cx,pz-cz),
                    dry=not wet,untended=e:HasTag("tendable_farmplant") or false,
                    excluded=e.no_oversized==true,stress=stress and stress.stress_points,
                    last_stage_stress=stress and stress.checkpoint_stress_points,
                    stage=e.components.growable and e.components.growable.stage}
            end
        end
        if #checks>0 then report.giant_checks=checks end
        if #visitors>0 then report.visitors=visitors end
        care.scan(a,home,plants,report,entities,dry_plant,inside)
        local ref=nil
        -- Prefer tile needing care. Otherwise fill one block before expanding.
        local charged=can(a)~=nil
        local best_score=-1
        for _,e in ipairs(plants) do
            local x,z=E.position(e)
            local _,wet=soil_at(x,z)
            local priority=e:HasTag("tendable_farmplant") and 3 or (not wet and charged and not e.is_oversized and 2 or 0)
            if priority>best_score then ref,best_score=e,priority end
        end
        -- On return, a different, already wet tile needing conversation
        -- must not hide the dry crop that triggered the water trip.
        if report.water_trip=="filled" and charged and dry_plant then ref,best_score=dry_plant,4 end
        local ready=Grid.inspect(G,E,a,field_centres,field_entities,radius,inside,report,safe)
        local chosen=nil
        for _,guid in ipairs(soil) do
            local e=G.Ents[guid]
            -- Prefer a free perimeter over filling the reserved centre of a second crop.
            if ready[guid] and e and (not chosen or (ready[chosen.GUID]==5 and ready[guid]~=5)
                or ((ready[chosen.GUID]==5)==(ready[guid]==5) and bucket(e).count>bucket(chosen).count)) then chosen=e end
        end
        if chosen and best_score<1 then ref=chosen end
        if candidate and fields<2 then
            opts[#opts+1]=candidate
        end
        local function inspect_tile(ref)
            local x,z=E.position(ref)
            local tx,tz=m:GetTileCoordsAtPoint(x,0,z)
            local n,wet=soil_at(x,z)
            local demand={0,0,0}
            local family,counts={},{}
            local tending,anchor,total,missed=nil,nil,0,0
            for _,e in ipairs(plants) do
                local px,pz=E.position(e)
                local i,j=m:GetTileCoordsAtPoint(px,0,pz)
                local def=e.plant_def
                local c=def and def.product
                if crops[c] and (px-x)^2+(pz-z)^2<=16 then family[c]=(family[c] or 0)+1 end
                if i==tx and j==tz then
                    total=total+1
                    if e.is_oversized then missed=missed+1 end
                    if def and (crops[c] or def.is_randomseed) and not e.is_oversized and not e:HasTag("farm_plant_killjoy") then
                        anchor=anchor or e
                        if e:HasTag("tendable_farmplant") then tending=tending or e end
                        if crops[c] then counts[c]=(counts[c] or 0)+1 end
                        for k,v in ipairs(def.nutrient_consumption or {}) do demand[k]=demand[k]+v end
                    end
                end
            end
            local cx,_,cz=m:GetTileCenterPoint(x,0,z)
            local tile={x=cx,z=cz,weeds_or_rot=bucket(ref).dirty,nutrients=n,wet=wet or false,counts=counts,family=family,plants=total,giants=missed,demand=demand,water_ready=can(a)~=nil}
            if anchor then
                local uid=anchor.GUID
                if not wet and tile.water_ready then opts[#opts+1]={id="water_"..uid,action="farm_water",target_guid=uid} end
                local best,score=nil,0
                for _,f in ipairs(inv:FindItems(function(i) return fertilizers[i.prefab] and i.components.fertilizer and i.components.deployable end)) do
                    -- Prefer closing real deficits, then avoid wasting a mixed or oversized dose.
                    local benefit,waste=0,0
                    for i,v in ipairs(f.components.fertilizer.nutrients) do
                        local useful=math.min(v,math.max(0,demand[i]-n[i]))
                        benefit=benefit+useful
                        waste=waste+v-useful
                    end
                    benefit=benefit*100-waste
                    if benefit>score then best,score=f.prefab,benefit end
                end
                if best then opts[#opts+1]={id="feed_"..uid.."_"..best,action="farm_feed",target_guid=uid,material=best} end
                if tending then opts[#opts+1]={id="tend_"..tending.GUID,action="farm_tend",target_guid=tending.GUID} end
            end
            return tile
        end
        if ref and G.TheWorld.components.farming_manager then
            tile=inspect_tile(ref)
            local visited={[bucket(ref).id]=tile}
            for _,plant in ipairs(plants) do
                local id=bucket(plant).id
                if not visited[id] then visited[id]=inspect_tile(plant) end
            end
            for _,plot in ipairs(report.grid or {}) do
                local i,j=m:GetTileCoordsAtPoint(plot.x,0,plot.z)
                local status=visited[i.."_"..j]
                if status and plot.phase~="approach" then
                    plot.wet=status.wet
                    plot.nutrients,plot.demand=status.nutrients,status.demand
                    plot.weeds_or_rot=status.weeds_or_rot
                    plot.counts=status.counts
                end
            end
        end
        local choices={}
        for seed in pairs(seeds) do choices[#choices+1]=seed end
        table.sort(choices,function(a,b)
            if a=="seeds" then return false end
            return b=="seeds" or a<b
        end)
        report.tile=tile
        report.seed_types=choices
        report.empty_mounds=#soil
        if chosen and bucket(chosen)==bucket(ref) then
            -- Each named seed can target a specific, presently free grid cell.
            -- Retain the preferred first mound for older callers and random seed runs.
            local function offer_soil(guid)
                for _,seed in ipairs(choices) do
                    if guid==chosen.GUID or seed~="seeds" then
                        opts[#opts+1]={id="sow_"..guid.."_"..seed,action="farm_sow",
                            seed=seed,target_guid=guid,cell=ready[guid]}
                    end
                end
            end
            offer_soil(chosen.GUID)
            for _,guid in ipairs(soil) do
                if guid~=chosen.GUID and ready[guid] and G.Ents[guid] and bucket(G.Ents[guid])==bucket(ref) then
                    offer_soil(guid)
                end
            end
        end
        report.verified=record(a)
        report.ripe=#picks
        -- A same-day field inspection survives a trip away, never a change of home.
        local r=report.verified
        local cycles=G.TheWorld.state.cycles
        -- A firepit within home range may be a whole screen away from the field.
        -- Keep the last complete inspection per tile. Partial sightings still
        -- offer live actions but cannot clear unseen cells.
        local observed_field=fields>0 or (near and number(tx) and number(tz))
        local previous,plots,by_key={},{},{}
        local function key(x,z) return x.."_"..z end
        for _,p in ipairs(r and r.last_plots or {}) do previous[key(p.x,p.z)]=p end
        local visible=false
        for _,c in ipairs(field_centres) do
            local dx,dz=math.abs(c.x-ax),math.abs(c.z-az)
            local full=(dx+2)^2+(dz+2)^2<=radius^2
            visible=visible or math.max(0,dx-2)^2+math.max(0,dz-2)^2<=radius^2
            local k=key(c.x,c.z)
            local p=previous[k]
            if full then
                p={x=c.x,z=c.z,day=number(cycles) and cycles+1 or nil,cells={},dry_cells={},tend_cells={},clear_cells={}}
                by_key[k]=p
            else observed_field=false end
            if p then table.insert(plots,p) end
        end
        local counts={}
        for _,e in ipairs(field_entities) do
            if safe(e) and (Grid.mound(e) or e.prefab=="farm_soil_debris"
                    or e:HasTag("farm_plant") or e:HasTag("weed")) then
                local x,z=E.position(e)
                local cx,_,cz=m:GetTileCenterPoint(x,0,z)
                local p=number(cx) and number(cz) and by_key[key(cx,cz)]
                if p then
                    local idx=5+math.floor((x-cx)/1.34+.5)+3*math.floor((z-cz)/1.34+.5)
                    local name=e.prefab
                    if e:HasTag("farm_plant") then
                        local ripe=mature(e)
                        local crop=e.plant_def and e.plant_def.product
                        if crop and crops[crop] and not e:HasTag("farm_plant_killjoy") then
                            counts[crop]=(counts[crop] or 0)+1
                            local giant=ripe and e.is_oversized and ripe==crop.."_oversized"
                            name=crop..(giant and ":giant" or (ripe and ":ripe" or ":growing"))
                            if giant and number(cycles) and G.print and not e._jev_giant_reported then
                                G.print("[FernFarm] mature_giant day="..(cycles+1).." product="..ripe
                                    .." tile="..cx..","..cz.." cell="..idx.." guid="..e.GUID)
                                e._jev_giant_reported=true
                            end
                        end
                    end
                    if e.prefab=="farm_soil_debris" or e:HasTag("weed") or e:HasTag("farm_plant_killjoy") then
                        table.insert(p.clear_cells,idx)
                    elseif e:HasTag("farm_plant") and not e.is_oversized then
                        local _,wet=soil_at(x,z)
                        if wet==false then table.insert(p.dry_cells,idx) end
                        if e:HasTag("tendable_farmplant") then table.insert(p.tend_cells,idx) end
                    end
                    table.insert(p.cells,idx..":"..name)
                end
            end
        end
        for _,p in ipairs(plots) do table.sort(p.cells) end
        if r and (fields>0 or observed_field) then r.last_plots=plots end
        report.field_view=observed_field and "full" or (visible and "partial" or "unseen")
        if r and observed_field then
            r.last_seen_fields=fields
            r.last_seen_plants=total
            r.last_seen_ripe=#picks
            if number(cycles) then r.last_seen_day=cycles+1 end
            r.last_seen_counts=counts
        elseif not observed_field then
            report.away_unobserved=true
        end
        if r and number(cycles) and observed_field then
            r.care_day=nil
            if fields==1 and total>0 and dry==0 and tending==0 and tile and tile.wet
                and tile.weeds_or_rot==0 and tile.nutrients and #tile.nutrients==3
                and not (report.need_shovel or report.need_hammer or report.hazardous_weed
                    or report.empty_can or report.water_trip or report.site_blocked)
                and (r.farm_tend or r.farm_water or r.farm_feed) then
                local enough=true
                for i=1,3 do
                    if tile.nutrients[i]<tile.demand[i] then enough=false end
                end
                if enough then r.care_day=cycles+1 end
            end
        end
        -- Bind each advertised stroke to its actual tile, not the nearest
        -- plot or the one currently selected for the nutrient display.
        for _,opt in ipairs(opts) do
            if opt.action=="farm_till" or opt.action=="farm_sow" or opt.action=="farm_level"
                or opt.action=="farm_weed" or opt.action=="farm_tend"
                or opt.action=="farm_water" or opt.action=="farm_feed" then
                local x,z=opt.x,opt.z
                local e=opt.target_guid and G.Ents[opt.target_guid]
                if e and e:IsValid() then x,z=E.position(e) end
                if x and z then
                    local cx,_,cz=G.TheWorld.Map:GetTileCenterPoint(x,0,z)
                    for _,plot in ipairs(report.grid or {}) do
                        if plot.x==cx and plot.z==cz and plot.phase~="approach" then
                            opt.tile_x,opt.tile_z=cx,cz
                            break
                        end
                    end
                end
            end
        end
        Breed.scan(G,E,a,home,report,safe)
        if r and near and report.cage then r.last_seen_cage=report.cage end
        return report
    end
    F.scan=scan
    function F.run(a,q)
        local curr=scan(a)
        if not curr then return false,"home_farm_unavailable" end
        for _,row in ipairs(curr.options) do
            if row.id==q.args.plot_id then
                q.job={op=row.action,args=row}
                return F.start(a,q.job)
            end
        end
        return false,"plot_changed_refresh"
    end


    return F
end
return M
