local CampMemory=require("jev_camp_memory")
local M={}
local Actions=require("jev_companion_actions")
local Nursery=require("jev_nursery")
local Duel=require("jev_tallbird_duel")
local Perception=require("jev_companion_perception")
local Storage=require("jev_companion_storage")
local Nextgen=require("jev_nextgen_primitives")
local Places=require("jev_companion_places")
local Presentation=require("jev_companion_presentation")
local SAFE_PICK={grass=true,sapling=true,berrybush=true,berrybush2=true,berrybush_juicy=true,carrot_planted=true,reeds=true,
    red_mushroom=true,green_mushroom=true,blue_mushroom=true}
local PHASES={"day","dusk","night"}
local function round(v) return math.floor(v*100+.5)/100 end
local function session_id(G)
    local meta=G.TheWorld and G.TheWorld.meta
    return (meta and meta.session_identifier)
        or (G.TheNet and G.TheNet.GetSessionIdentifier and G.TheNet:GetSessionIdentifier()) or nil
end
local function world_time(G)
    local world=G.TheWorld
    local state=world.state
    local world_id=session_id(G)
    local time={world_id=world_id,day=(state.cycles or 0)+1,phase=state.phase,time=state.time,
        season=state.season,remaining_days_in_season=state.remainingdaysinseason,
        moonphase=state.moonphase,isfullmoon=state.isfullmoon==true,
        world_temperature=type(state.temperature)=="number" and round(state.temperature) or nil,
        frog_rain=Perception.frog_rain(G),israining=state.israining==true,issnowing=state.issnowing==true}
    local clock=world.net and world.net.components and world.net.components.clock
    local segment=G.TUNING and G.TUNING.SEG_TIME
    if not (clock and clock.OnSave and type(segment)=="number" and segment>0) then return time end

    -- The master clock's save hook is a read-only snapshot of its networked values.
    local data=clock:OnSave()
    if not (data and data.segs and type(data.cycles)=="number" and type(data.remainingtimeinphase)=="number") then return time end
    local durations,current={},nil
    for index,phase in ipairs(PHASES) do
        local segs=data.segs[phase]
        if type(segs)~="number" or segs<0 then return time end
        durations[phase]=segs*segment
        if phase==data.phase then current=index end
    end
    if not current or durations[data.phase]<=0 then return time end
    time.day,time.phase=data.cycles+1,data.phase
    local elapsed=durations[time.phase]-data.remainingtimeinphase
    local total=0
    for index,phase in ipairs(PHASES) do
        if index<current then elapsed=elapsed+durations[phase] end
        total=total+durations[phase]
    end
    time.time=math.max(0,math.min(1,elapsed/total))
    time.phase_duration_seconds=durations
    time.seconds_until_next_phase=math.max(0,data.remainingtimeinphase)
    for offset=1,#PHASES do
        local phase=PHASES[(current+offset-1)%#PHASES+1]
        if durations[phase]>0 then time.next_phase=phase;break end
    end
    return time
end
function M.new(G,reply,validate_text,encoded_size,trace,options)
    options=type(options)=="table" and options or {}
    local scan_radius=tonumber(options.scan_radius) or 20
    if scan_radius<10 then scan_radius=10 elseif scan_radius>25 then scan_radius=25 end
    local action_delay_ms=tonumber(options.action_delay_ms) or 0
    if action_delay_ms<0 then action_delay_ms=0 elseif action_delay_ms>1000 then action_delay_ms=1000 end
    local E={now=G.GetTime,reply=reply,validate_text=validate_text,encoded_size=encoded_size,trace=trace,
        resource_radius=math.min(20,scan_radius),
        scan_radius=scan_radius,action_delay_ms=action_delay_ms,wicker_squad=options.host_wicker==true}
    function E.is_host_manager(player)
        if not player or not player.userid or not (((options.host_wicker or options.solo_wicker or options.duo_wicker) and player.prefab=="wickerbottom")
            or (options.host_wendy and player.prefab=="wendy")) then return false end
        if G.ThePlayer==player and G.TheNet:GetIsHosting() then return true end
        return G.TheNet.GetIsServerOwner and G.TheNet:GetIsServerOwner(player.userid)==true or false
    end
    function E.position(a) local x,_,z=a.Transform:GetWorldPosition();return x,z end
    function E.distance(a,b) return math.sqrt(a:GetDistanceSqToInst(b)) end
    function E.dead(a)
        return (a.HasTag and a:HasTag("playerghost")) or a.components.health:IsDead()
    end
    require("jev_ghost_return").install(G,E)
    require("jev_hound_defense").install(G,E)
    function E.save_buddy(a)
        local record,references=a:GetSaveRecord()
        record.id=a.GUID
        if E.dead(a) then
            record.data=record.data or {}
            record.data.is_ghost=true
        end
        return record,references
    end
    function E.load_buddy(record,newents)
        local a=G.SpawnSaveRecord(record,newents)
        if a and a:IsValid() then
            -- Saved NPCs can sleep before the controller binds them. Keep
            -- their native locomotor alive across this short loading gap.
            if (not a.userid or a.userid=="") and a.entity and a.entity.SetCanSleep and a.DoTaskInTime then
                a.entity:SetCanSleep(false)
                a:DoTaskInTime(30,function(inst)
                    if inst:IsValid() and not inst._jev_companion_keepawake then
                        inst.entity:SetCanSleep(true)
                    end
                end)
            end
            return a
        end
        if trace then trace("buddy_restore_failed",{saved_guid=record.id}) end
    end
    function E.stop(a) a:ClearBufferedAction();a.components.locomotor:Clear();a.components.locomotor:Stop() end
    function E.set_name(a,name) return Presentation.set_name(G,a,name) end
    function E.set_skin(a,skin) return Presentation.set_skin(G,a,skin) end
    E.infer_skin=Presentation.infer_skin
    E.resolve_skin=Presentation.resolve_skin
    function E.give_flower(a)
        if a.prefab~="wendy" or E.dead(a) then return end
        local inv=a.components.inventory
        if inv and not inv:IsFull() and not inv:Has("abigail_flower",1) then
            local item=G.SpawnPrefab("abigail_flower")
            if item then inv:GiveItem(item) end
        end
    end
    -- Use Wendy's own bonded ghost, flower and vanilla stategraph. Do not
    -- summon from a human slot, manufacture flowers or skip the bond timer.
    function E.casting_sister(a)
        return a and a.prefab=="wendy" and a.sg and a.sg.currentstate and
            a.sg.currentstate.name=="summon_abigail" and a.sg:HasStateTag("busy")
    end
    local function companion_sister(a,pet)
        local old=a._jev_awake_sister
        if old==pet then return end
        if old and old:IsValid() and old.entity.SetCanSleep then old.entity:SetCanSleep(true) end
        a._jev_awake_sister=nil
        if pet and pet:IsValid() and pet.entity.SetCanSleep then
            pet.entity:SetCanSleep(false)
            a._jev_awake_sister=pet
        end
    end
    local NON_THREAT_ALLY={chester=true,hutch=true,glommer=true,abigail=true,bernie_active=true,bernie_big=true}
    local function personal_shadow(e)
        return e.prefab=="crawlinghorror" or e.prefab=="terrorbeak"
    end
    function E.passive_shadow(a,e)
        if not personal_shadow(e) then return false end
        local combat=e.components and e.components.combat
        if not combat or combat.target==a then return false end
        -- DST returns nil for ordinary sanity (inducedinsanity is unset).
        -- After recovery an existing target can still be chased for several seconds.
        local sanity=a.components and a.components.sanity
        local insane=sanity and (sanity.IsInsane or sanity.IsCrazy)
        return insane~=nil and not insane(sanity)
    end
    local function boss(e)
        return e.HasTag and (e:HasTag("epic") or e:HasTag("raidboss") or e:HasTag("boss"))
    end
    -- Autumn pond/den sorties. Threat type, health and light decide whether
    -- to engage; the number of animals and existing drops do not.
    local quarry={frog=true,spider=true}
    -- Count observed damage events independently of the frog/spider hunt stance.
    -- Repeated snapshots and re-summoning the same ghost must not add listeners.
    function E.observe_sister_hits(a,pet)
        if pet and pet:IsValid() and pet.ListenForEvent and not pet._jev_combat_observer then
            pet._jev_combat_observer=true
            pet:ListenForEvent("onhitother",function(ghost,data)
                if not data or not data.target or (data.damageresolved or data.damage or 0)<=0 then return end
                local owner=ghost._playerlink
                local bond=owner and owner:IsValid() and owner.components.ghostlybond
                if bond and bond.summoned and bond.ghost==ghost then
                    owner._jev_sister_combat_hits=(owner._jev_sister_combat_hits or 0)+1
                end
            end)
        end
        return a._jev_sister_combat_hits or 0
    end
    local function can_hunt(a,pet)
        local w,c=G.TheWorld.state,a.components
        -- A fresh portal revival often leaves Wendy at 50/150. Only let a
        -- healthy sister take the lead in daylight when Wendy isn't targeted.
        local covered=w.isday and not w.isnight and (c.health.currenthealth or 0)>=45
            and pet and pet:IsValid() and pet.components.health and pet.components.health:GetPercent()>=.80
            and not (c.combat and c.combat.target)
        -- These describe the automatic hunt stance only, not permission to plan an attack.
        if not pet or not pet:IsValid() then return false,"not_summoned" end
        if not pet.components.combat or not pet.components.health then return false,"unknown_pet_state" end
        if E.distance(a,pet)>12 then return false,"too_far" end
        if pet.components.health:GetPercent()<.55 then return false,"sister_hurt" end
        if not (c.health:GetPercent()>=.50 or covered) then return false,"wendy_hurt" end
        if not c.hunger or c.hunger.current<=12 then return false,"wendy_hungry" end
        if not c.inventory or c.inventory:IsFull() then return false,"no_space" end
        if w.isnight then return false,"night" end
        if w.season~="autumn" then return false,"outside_autumn" end
        return true
    end
    function E.sister_status(a,state)
        local bond=a.components.ghostlybond
        local pet=bond and bond.summoned and bond.ghost
        state.sister_summoned=pet and pet:IsValid() or false
        state.sister_ready,state.sister_reason=can_hunt(a,pet)
        state.sister_starts=a._jev_hunt_starts or 0
        state.sister_hits=a._jev_hunt_hits or 0
        state.sister_combat_hits=E.observe_sister_hits(a,pet)
        state.sister_active=state.sister_summoned and pet.is_defensive==false or false
        if not state.sister_summoned then return end
        local hp=pet.components.health
        state.sister_health=hp and hp.currenthealth
        state.sister_health_max=hp and hp.maxhealth
        state.sister_distance=round(E.distance(a,pet))
        local target=pet.components.combat and pet.components.combat.target
        state.sister_target=target and target:IsValid() and target.prefab or nil
    end
    local function find_quarry(a,pet,range)
        local x,z=E.position(a)
        local candidate,nearest,kind
        for _,m in ipairs(G.TheSim:FindEntities(x,0,z,range,{"_combat"},{"player","playerghost","INLIMBO","companion"})) do
            local mc=m.components
            if m~=pet and mc.health and not mc.health:IsDead() and not (mc.follower and mc.follower.leader) then
                if quarry[m.prefab] then
                    if kind and kind~=m.prefab then return nil,true end
                    kind=m.prefab
                    local d=E.distance(a,m)
                    if (not nearest or d<nearest) and pet.components.combat:CanTarget(m)
                        and not pet.components.combat:IsAlly(m) then candidate,nearest=m,d end
                elseif m.prefab~="spiderden" and not E.passive_shadow(a,m)
                    and (m:HasTag("hostile") or m:HasTag("monster")) then return nil,true end
            end
        end
        return candidate
    end
    -- Defensive cover is local, even at night or when the inventory is full.
    -- Never turn the food hunt into a free-roaming attack order.
    local function managed_wendy(r,a)
        if not a or a.prefab~="wendy" or not r or r.buddy~=a or r.lease_expired then return false end
        if not r.is_self and a~=r.player then return r.portal_auto and a._jev_companion_owner end
        local slot=a._jev_companion_slot
        return r.is_self and r.host_return and a==r.player and slot and slot.host_manager
            and slot.id=="buddy1" and E.is_host_manager(a)
    end
    local function cover_ready(r,a,pet)
        local bond=a.components.ghostlybond
        return managed_wendy(r,a) and a:IsValid() and not E.dead(a)
            and bond and bond.summoned and bond.ghost==pet and pet and pet:IsValid()
            and pet._playerlink==a and not pet._is_transparent and pet.components.combat and pet.components.health
            and not (pet.components.timer and pet.components.timer:TimerExists("block_retargets"))
            and pet.components.health:GetPercent()>=.35 and E.distance(a,pet)<=12
    end
    local nests={wasphive=true,beehive=true,spiderden=true,beebox=true}
    local function cover_score(r,a,pet,m)
        local mc=m.components
        if m==a or m==pet or m==r.player or m._jev_companion_owner or NON_THREAT_ALLY[m.prefab]
            or nests[m.prefab] or not mc.combat or not mc.health or mc.health:IsDead()
            or (mc.follower and mc.follower.leader) or m:HasTag("structure") or m:HasTag("wall")
            or m.isplayer or mc.minigame_participator or (m.entity and not m.entity:IsVisible())
            or m:HasTag("ghost") or m:HasTag("INLIMBO")
            or m:HasTag("noauradamage") or m:HasTag("notarget") or E.passive_shadow(a,m) then return end
        local t=mc.combat.target
        local attacking=t and (t==a or t==pet or t==r.player or t._jev_companion_owner==a._jev_companion_owner)
        local bee=m.prefab=="killerbee"
        local d=E.distance(a,m)
        if d>12 or (not attacking and not bee and
            (d>7 or quarry[m.prefab] or not m:HasTag("hostile"))) then return end
        local c=pet.components.combat
        if E.distance(pet,m)>14 or not c:CanTarget(m) or c:IsAlly(m) then return end
        -- Prefer real attackers, then red bees. Keep a live target within a tier.
        return (attacking and 0 or 64)+(bee and 0 or 32)+(c.target==m and 0 or 16)+d
    end
    -- Switch stance on arrival, even before a pond spawns its first frog.
    -- Only this timer owns the stance it started. Normal defence resumes on exit.
    local function near_hunting_site(a)
        local x,z=E.position(a)
        for _,e in ipairs(G.TheSim:FindEntities(x,0,z,10,nil,{"INLIMBO","burnt"})) do
            if (e.prefab=="pond" and not e.frozen) or e.prefab=="spiderden" then return true end
        end
        return false
    end
    local function hunt_group(r,a,pet)
        if r.sister_stance or not pet.is_defensive or not pet.BecomeAggressive or not pet.BecomeDefensive
            or not pet.components.combat.SetRetargetFunction or pet._playerlink~=a then return end
        pet:BecomeAggressive()
        if pet.is_defensive then return end
        -- Keep the vanilla aggressive brain but never auto-pick neutral animals.
        pet.components.combat:SetRetargetFunction(nil,nil)
        r.sister_stance=pet
        a._jev_hunt_starts=(a._jev_hunt_starts or 0)+1
        local function onhit(_,data)
            if not data or not data.target or (data.damageresolved or data.damage or 0)<=0 then return end
            if data.target==r.cover_target and r.sister_stance==pet then
                if trace and not r.cover_hit then
                    trace("sister_cover_hit",{buddy_guid=a.GUID,prefab=data.target.prefab,target_guid=data.target.GUID})
                end
                r.cover_hit=true
            end
            if quarry[data.target.prefab] then
                a._jev_hunt_hits=(a._jev_hunt_hits or 0)+1
            end
        end
        pet:ListenForEvent("onhitother",onhit)
        local start=G.GetTime()
        local idle_until=start+8
        local timer
        timer=pet:DoPeriodicTask(.25,function()
            local c=pet.components.combat
            local target=c and c.target
            local now=G.GetTime()
            local owns=r.sister_stance==pet
            local marked=owns and r.cover_target
            if marked and now<(r.cover_until or 0) and not pet.is_defensive and cover_ready(r,a,pet)
                and marked:IsValid() and not boss(marked) and (not target or target==marked)
                and cover_score(r,a,pet,marked) then return end
            if owns and not marked and not r.lease_expired and now>=(r.sister_boss_until or 0)
                and managed_wendy(r,a)
                and a:IsValid() and not E.dead(a) and not r.escape
                and pet._playerlink==a and not pet.is_defensive and can_hunt(a,pet)
                and now-start<22 then
                if target and target:IsValid() and quarry[target.prefab] and E.distance(a,target)<=12 then
                    idle_until=now+2
                    return
                end
                if not target and now<idle_until and (now-start>=8 or near_hunting_site(a)) then return end
            end
            timer:Cancel()
            pet:RemoveEventCallback("onhitother",onhit)
            if owns then r.sister_stance=nil;r.cover_target=nil;r.cover_until=nil;r.cover_hit=nil end
            if pet._playerlink==a and not pet.is_defensive then
                if c and target and (target==marked or quarry[target.prefab]) then c:SetTarget(nil) end
                pet:BecomeDefensive()
            end
        end)
    end
    function E.sister_cover(r,now)
        local a=r.buddy
        if not managed_wendy(r,a) or now<(r.sister_scan or 0) then return end
        r.sister_scan=now+.25
        local bond=a.components.ghostlybond
        local pet=bond and bond.summoned and bond.ghost
        if r.sister_stance and (r.sister_stance~=pet or not r.sister_stance:IsValid()) then
            -- Removed entities lose periodic tasks, so their timer may never clean up.
            r.sister_stance=nil;r.cover_target=nil;r.cover_hit=nil
        end
        r.cover_until=nil
        if not cover_ready(r,a,pet) then return end
        local x,z=E.position(a)
        local best,score
        for _,m in ipairs(G.TheSim:FindEntities(x,0,z,16,{"_combat"},{"INLIMBO","player","playerghost","companion"})) do
            if m:IsValid() then
                if boss(m) and not (m.components.health and m.components.health:IsDead()) then
                    r.sister_boss_until=now+1
                    return
                end
                local cost=cover_score(r,a,pet,m)
                if cost and (not score or cost<score) then best,score=m,cost end
            end
        end
        if not best or now<(r.sister_boss_until or 0) then return end
        if pet.is_defensive and not r.sister_stance then hunt_group(r,a,pet) end
        if r.sister_stance~=pet or pet.is_defensive then return end
        local c=pet.components.combat
        if c.target~=best then c:SetTarget(best) end
        if c.target~=best then return end
        if r.cover_target~=best then
            r.cover_hit=nil
            if trace then trace("sister_intercept",{buddy_guid=a.GUID,target_guid=best.GUID,prefab=best.prefab}) end
        end
        r.cover_target=best
        r.cover_until=now+.75
    end
    function E.sister_guard(r,now)
        local a=r.buddy
        if not managed_wendy(r,a) or E.dead(a) or r.escape then return false end
        if E.casting_sister(a) then return true end
        if now<(r.sister_check or 0) then return false end
        local c=a.components
        local bond=c.ghostlybond
        companion_sister(a,bond and bond.summoned and bond.ghost or nil)
        if bond and bond.summoned then
            r.sister_check=now+1
            local pet=bond.ghost
            if r.cover_target or now<(r.sister_boss_until or 0) or not can_hunt(a,pet) then return false end
            local target=pet.components.combat.target
            if target and (not target:IsValid() or not quarry[target.prefab]) then return false end
            local followup=now<(r.hunt_until or 0)
            local candidate,unsafe=find_quarry(a,pet,followup and 12 or 10)
            if unsafe then return false end
            if candidate then
                if not followup then r.hunt_until=now+40 end
                hunt_group(r,a,pet)
                if not target then pet.components.combat:SetTarget(candidate) end
            elseif not target and pet.is_defensive and G.TheWorld.state.isday
                and now>=(r.site_ready_after or 0) and near_hunting_site(a) then
                r.site_ready_after=now+35
                hunt_group(r,a,pet)
            end
            return false
        end
        if r.active then return false end
        r.sister_check=now+2
        if not (bond and bond.notsummoned and bond.ghost and bond.ghost:IsValid()
            and c.inventory and c.locomotor and a.sg and G.ACTIONS.CASTSUMMON)
            or a.sg:HasStateTag("busy") or a:GetBufferedAction()
            or G.TheWorld.state.isnight or (c.health and c.health.currenthealth<20)
            or (c.hunger and c.hunger.current<15)
            or (c.temperature and c.temperature:GetCurrent()<=8)
            or (c.combat and c.combat.target) or #E.threats(a)>0 then return false end
        local flower=c.inventory:FindItem(function(i)
            return i.prefab=="abigail_flower" and i.components.summoningitem~=nil
        end)
        if not flower then return false end
        r.sister_check=now+12
        -- Wake the bonded entity before ReturnToScene. Waking it after
        -- CASTSUMMON can strand the native appear state outside player range.
        companion_sister(a,bond.ghost)
        c.locomotor:PushAction(G.BufferedAction(a,nil,G.ACTIONS.CASTSUMMON,flower),true)
        return true
    end
    local function keep_torch_light_awake(item)
        if not item or item.prefab~="torch" or not item.fires then return end
        for _,fx in ipairs(item.fires) do
            local function awake(v)
                if v and v:IsValid() and v.entity and v.entity.SetCanSleep and not v._buddy_lit then
                    v.entity:SetCanSleep(false)
                    v._buddy_lit=true
                end
            end
            awake(fx)
            awake(fx._light)
        end
    end
    -- Native firepit/campfire spawns an independent campfirefire child light.
    -- Away from a real player that child sleeps even while the companion is
    -- awake, leaving the burning hearth dark (IsInLight() == false) so Charlie
    -- strikes right beside a lit fire. Keep the hearth and its transient fire
    -- FX awake while burning; native extinguish/depletion still removes the FX
    -- and the hearth timer restores normal sleep after the companion leaves.
    local function keep_fire_light_awake(fire)
        if not fire or not fire:IsValid() then return end
        local function awake(v)
            if v and v:IsValid() and v.entity and v.entity.SetCanSleep and not v._buddy_lit then
                v.entity:SetCanSleep(false)
                v._buddy_lit=true
            end
        end
        if fire.entity and fire.entity.SetCanSleep and fire.DoTaskInTime and not fire._buddy_fire_awake then
            fire.entity:SetCanSleep(false)
            fire._buddy_fire_awake=true
            fire:DoTaskInTime(60,function(inst)
                if inst:IsValid() then
                    inst._buddy_fire_awake=nil
                    if inst.entity and inst.entity.SetCanSleep then inst.entity:SetCanSleep(true) end
                end
            end)
        end
        awake(fire._light)
        local b=fire.components and fire.components.burnable
        if b and b.fxchildren then
            for _,fx in ipairs(b.fxchildren) do
                awake(fx)
                local ffx=fx and fx.components and fx.components.firefx
                local light=(ffx and ffx.light) or (fx and fx._light)
                awake(light)
                if ffx and ffx.level and ffx.level>0 and ffx.UpdateRadius
                    and light and light.Light and light.Light.GetRadius
                    and light.Light:GetRadius()<=0 then
                    if light.Light.Enable then light.Light:Enable(true) end
                    ffx:UpdateRadius()
                end
            end
        end
    end
    function E.watch_torch(a)
        -- Restored equipment may have emitted "equip" before the companion attached.
        local inv=a.components and a.components.inventory
        if inv and inv.GetEquippedItem then
            keep_torch_light_awake(inv:GetEquippedItem(G.EQUIPSLOTS.HANDS))
        end
        if a.ListenForEvent and not a._jev_companion_torch_listener then
            a._jev_companion_torch_listener=function(inst,data)
                -- itemranout can equip a replacement between two server ticks.
                keep_torch_light_awake(data and data.item)
            end
            a:ListenForEvent("equip",a._jev_companion_torch_listener)
        end
    end
    function E.watch_combat(a)
        if not trace or not a.ListenForEvent or a._jev_combat_watch then return end
        a._jev_combat_watch=true
        a:ListenForEvent("attacked",function(inst,hit)
            if not inst._jev_companion_owner or not hit then return end
            local c=inst.components
            local head=c.inventory and c.inventory:GetEquippedItem(G.EQUIPSLOTS.HEAD)
            local armor=head and head.components.armor
            local x,z=E.position(inst)
            local attacker=hit.attacker
            local event={buddy_guid=inst.GUID,attacker=attacker and attacker.prefab,
                attacker_guid=attacker and attacker.GUID,damage=hit.damageresolved or hit.damage,
                raw_damage=hit.original_damage,hp=c.health and c.health.currenthealth,
                helmet=head and head.prefab,armor_left=armor and armor:GetPercent(),
                x=x,z=z,time=E.now()}
            inst._jev_last_hit=event
            local chase=inst._jev_tree_chase
            if chase and event.attacker_guid==chase.guid and event.time-chase.seen<15 then
                chase.hits=chase.hits+1
            end
            trace("buddy_hit",event)
        end)
    end
    function E.activate(a)
        E.watch_combat(a)
        E.watch_torch(a)
        if trace and a.ListenForEvent and not a._jev_companion_death_listener then
            a._jev_companion_death_listener=true
            a:ListenForEvent("death",function(inst,data)
                if not inst._jev_companion_owner then return end
                local x,z=E.position(inst)
                trace("buddy_death",{buddy_guid=inst.GUID,cause=data and data.cause,
                    afflicter=data and data.afflicter and data.afflicter.prefab,
                    phase=G.TheWorld.state.phase,x=x,z=z})
            end)
        end
        if a.entity and a.entity.SetCanSleep then
            a.entity:SetCanSleep(false);a._jev_companion_keepawake=true
        end
        -- Vanilla GIVETOPLAYER requires the receiver's own inventory to be open.
        -- Wilson already has the native non-destructive player trader component.
        local inv=a.components.inventory
        if inv and inv.Open and not inv:IsOpenedBy(a) then
            a._jev_companion_opened_inventory=true;inv:Open()
        end
    end
    function E.deactivate(a)
        if a and a._jev_awake_sister then companion_sister(a,nil) end
        if a._jev_companion_torch_listener and a.RemoveEventCallback then
            a:RemoveEventCallback("equip",a._jev_companion_torch_listener)
            a._jev_companion_torch_listener=nil
        end
        if a:IsValid() and a._jev_companion_keepawake and a.entity and a.entity.SetCanSleep then a.entity:SetCanSleep(true) end
        a._jev_companion_keepawake=nil
        if a:IsValid() and a._jev_companion_opened_inventory and a.components.inventory.Close then a.components.inventory:Close() end
        a._jev_companion_opened_inventory=nil
    end
    function E.motion(a)
        local loco=a.components.locomotor;local path=loco.path or {}
        local asleep;if a.IsAsleep then asleep=a:IsAsleep() end
        return {asleep=asleep,
            state=a.sg and a.sg.currentstate and a.sg.currentstate.name or nil,
            moving=loco.WantsToMoveForward and loco:WantsToMoveForward() or false,
            updating=loco.isupdating==true,path_pending=path.handle~=nil,path_steps=path.steps and #path.steps or 0}
    end
    function E.move(a,x,z) a.components.locomotor:GoToPoint(G.Vector3(x,0,z),nil,true);return true end
    function E.follow(a,owner,recover)
        E.activate(a)
        if a.IsAsleep and a:IsAsleep() then return true,"waking" end
        if recover then E.stop(a) end -- Clear failed searches and the native last-destination cache.
        a.components.locomotor:GoToEntity(owner,nil,true)
        return true
    end
    function E.arrived(a,x,z,leg)
        local ax,az=E.position(a)
        local d2=(ax-x)^2+(az-z)^2
        local radius=math.min(2.5,leg and leg.arrival_radius or 2.5)
        if d2>radius^2 then return false end
        -- A normal move can stop outside the web. Finish an intentional
        -- approach at the first native contact, or at the requested point.
        if leg and leg.web_probe then
            return d2<=.75^2 or (a.components.locomotor and a.components.locomotor.wasoncreep==true)
        end
        return true
    end
    function E.valid_point(a,x,z,radius)
        local ax,az=E.position(a)
        return (ax-x)^2+(az-z)^2<=(radius or 20)^2 and G.TheWorld.Map:IsPassableAtPoint(x,0,z) and G.TheWorld.Map:IsAboveGroundAtPoint(x,0,z)
    end
    function E.unmap(a)
        local icon=a._jev_companion_mapicon
        if icon and icon:IsValid() then icon:Remove() end
        a._jev_companion_mapicon=nil;a._jev_companion_mapplayer=nil
    end
    function E.map_bind(player,a)
        local icon=a._jev_companion_mapicon
        if icon and icon:IsValid() and a._jev_companion_mapplayer==player then return true end
        E.unmap(a)
        icon=G.SpawnPrefab and G.SpawnPrefab("globalmapiconnamed")
        if not icon then return false,"map_icon_unavailable" end
        if not icon.TrackEntity or not icon.Network or not icon.Network.SetClassifiedTarget or not icon.AddComponent then
            icon:Remove();return false,"map_icon_not_supported"
        end
        -- Match vanilla private map markers, including listen-server restrictions.
        -- The marker remains networked beyond the actor's client visibility range.
        icon:AddTag("globalmapicon_player")
        icon.MiniMapEntity:SetPriority(11)
        if icon._target_displayname then
            icon._target_displayname:set("伙伴："..(a._jev_companion_name or (a.GetDisplayName and a:GetDisplayName() or "Wilson")))
        end
        icon:TrackEntity(a,"player_"..player.userid,(a.prefab or "wilson")..".png")
        icon.Network:SetClassifiedTarget(player)
        -- Use the private marker as the revealing source. Its transform already
        -- follows the companion, and removing it also stops the native timer.
        -- Do not alter any maprevealer component installed on the actor by other mods.
        icon:AddComponent("maprevealer")
        icon.components.maprevealer.revealperiod=1
        icon.components.maprevealer:SetPrivateOwner(player)
        a._jev_companion_mapicon=icon;a._jev_companion_mapplayer=player
        return true
    end
    function E.find_buddy(player)
        local x,z=E.position(player);local chosen,distance
        for _,a in ipairs(G.TheSim:FindEntities(x,0,z,20,{"player"},{"INLIMBO","playerghost"})) do
            local c=a.components or {}
            if a~=player and a.prefab=="wilson" and (not a.userid or a.userid=="") and not a.brain
                and not a._jev_companion_owner and not a._jev_probe_owner
                and not a._jev_companion_slot
                and (not a._jev_companion_created_for or a._jev_companion_created_for==player.userid)
                and a.sg and c.locomotor and c.inventory and c.health and not E.dead(a) then
                local d=E.distance(a,player);if not distance or d<distance then chosen,distance=a,d end
            end
        end
        return chosen
    end
    -- Only a newly created NPC reaches this path. A full OnNewSpawn would
    -- also register a human join and apply late-join / seasonal assistance.
    local function give_spawn_items(a)
        local items=a.starting_inventory
        if items and #items>0 then
            require("prefabs/player_common_extensions").GivePlayerStartingItems(a,items)
        end
        a.starting_inventory=nil
    end
    function E.spawn_buddy(player,character)
        if not player.components.health or player.components.health:IsDead() or player:HasTag("playerghost") then
            return nil,"owner_not_alive"
        end
        local px,pz=E.position(player)
        local sx,sz
        for _,radius in ipairs({2,3,4}) do
            for n=0,7 do
                local x,z=px+math.cos(n*math.pi/4)*radius,pz+math.sin(n*math.pi/4)*radius
                local clear=true
                for step=0,8 do
                    local tx,tz=px+(x-px)*step/8,pz+(z-pz)*step/8
                    if not G.TheWorld.Map:IsPassableAtPoint(tx,0,tz) or not G.TheWorld.Map:IsAboveGroundAtPoint(tx,0,tz) then clear=false;break end
                end
                if clear then
                    for _,e in ipairs(G.TheSim:FindEntities(x,0,z,4,nil,{"INLIMBO","FX","DECOR"})) do
                        local bx,bz=E.position(e)
                        local physics=e.GetPhysicsRadius and e:GetPhysicsRadius(0) or (e:HasTag("player") and .5 or 0)
                        if e:HasTag("fire") or ((e.components or {}).burnable and e.components.burnable:IsBurning())
                            or physics>0 and (bx-x)^2+(bz-z)^2<(physics+.6)^2 then clear=false;break end
                    end
                end
                if clear then sx,sz=x,z;break end
            end
            if sx then break end
        end
        if not sx then return nil,"no_safe_spawn_land" end
        local a=G.SpawnPrefab(character or "wilson")
        if not a then return nil,"spawn_failed" end
        local c=a.components or {}
        if a.userid and a.userid~="" or not a.sg or not c.locomotor or not c.inventory or not c.health then
            if a.Remove then a:Remove() end
            return nil,"invalid_spawned_companion"
        end
        a.Transform:SetPosition(sx,0,sz)
        if not pcall(give_spawn_items,a) then
            if a.Remove then a:Remove() end
            return nil,"starting_inventory_failed"
        end
        return a
    end
    local function inventory(a)
        local rows,counts={},{}
        for _,item in ipairs(a.components.inventory:FindItems(function() return true end)) do
            local stack=item.components.stackable;local count=stack and stack:StackSize() or 1
            counts[item.prefab]=(counts[item.prefab] or 0)+count
            if #rows<32 then rows[#rows+1]={prefab=item.prefab,count=count,guid=item.GUID} end
        end
        return rows,counts
    end
    function E.count(a,prefab) local _,counts=inventory(a);return counts[prefab] or 0 end
    function E.clear_bird_nest(a,e) return Duel.clear_nest(G,E,a,e) end
    local function target(a,e)
        local max_r=E.resource_radius
        if e==a or not e:IsValid() or e:HasTag("INLIMBO") or e:HasTag("heavy") or e:HasTag("fire") or E.distance(a,e)>max_r then return end
        local c=e.components or {}
        if c.burnable and c.burnable:IsBurning() then return end
        local kind,product,lure
        if e.prefab=="tallbirdnest" and c.pickable and c.pickable.product=="tallbirdegg"
            and c.pickable:CanBePicked() and not E.clear_bird_nest(a,e) then
            lure=Duel.nest_lure(G,E,a,e)
        end
        -- A set trap is working, not loose loot to sweep up on the way out.
        if (e.prefab=="trap" or e.prefab=="birdtrap") and c.trap and (c.trap.isset or c.trap:IsSprung()) then return end
        if c.inventoryitem and c.inventoryitem.canbepickedup and not c.inventoryitem:IsHeld() then kind,product="pickup",e.prefab
        elseif (SAFE_PICK[e.prefab] or (e.prefab=="statueglommer" and G.TheWorld.state.isfullmoon
                and c.pickable and c.pickable.product=="glommerflower")
                or (e.prefab=="tallbirdnest" and c.pickable
                and c.pickable.product=="tallbirdegg" and (lure or E.clear_bird_nest(a,e)))
                or (e.prefab=="flower" and e.animname and e.animname~="rose"
                and c.pickable and c.pickable.product=="petals"))
            and c.pickable and c.pickable:CanBePicked() and c.pickable.caninteractwith
            and not c.pickable:IsStuck() then kind,product="pick",c.pickable.product end
        if not kind or type(product)~="string" then return end
        local x,z=E.position(e)
        return {guid=e.GUID,prefab=e.prefab,product=product,kind=kind,nest_lure=lure,
            set_aside=kind=="pickup" and CampMemory.resting(a,e,E.now()) or nil,
            can_take=kind~="pickup" or a.components.inventory:CanAcceptCount(e,1)>0,distance=round(E.distance(a,e)),x=round(x),z=round(z)}
    end
    function E.collect_target(a,guid) local e=G.Ents[guid];return e and target(a,e) end
    function E.clear_collect_path(a,t)
        local x,z=E.position(a)
        local pf=G.TheWorld.Pathfinder
        return pf and pf:IsClear(x,0,z,t.x,0,t.z,a.components.locomotor.pathcaps)
    end
    function E.juicy_drops(a,x,z)
        local rows={}
        for _,e in ipairs(G.TheSim:FindEntities(x,0,z,4,nil,{"INLIMBO","FX","DECOR"})) do
            if e.prefab=="berries_juicy" and e:IsValid() then
                local _,height=e.Transform:GetWorldPosition()
                local item=height<=.15 and target(a,e)
                if item and not item.set_aside and item.kind=="pickup" then rows[#rows+1]=item end
            end
        end
        table.sort(rows,function(u,v) return u.distance<v.distance end)
        return rows
    end
    function E.nursery_pick(a,t)
        return Nursery.receipt(E,a,G.Ents[t.guid],"picked")
    end
    function E.collect(a,row,success,failure)
        local action=row.kind=="pickup" and G.ACTIONS.PICKUP or G.ACTIONS.PICK
        local act=G.BufferedAction(a,G.Ents[row.guid],action)
        if success then act:AddSuccessAction(success) end
        if failure then act:AddFailAction(failure) end
        a.components.locomotor:PushAction(act,true)
        return true
    end
    E.clear_duel=Duel.clear
    function E.single_bird(a,t,now)
        local ok,reason,flock=Duel.safe(G,E,a,t,false)
        if not ok then return false,reason end
        return Duel.step(G,E,a,t,now,flock)
    end
    local native=Actions.new(G,E)
    function E.bin_save(a,owner_userid)
        if E._home_farm and E._home_farm.save_bins then
            return E._home_farm.save_bins(a,owner_userid)
        end
    end
    function E.bin_load(a,owner_userid,data,newents)
        if E._home_farm and E._home_farm.load_bins then
            return E._home_farm.load_bins(a,owner_userid,data,newents)
        end
    end
    local perception=Perception.new(G,E)
    E.wormhole=require("jev_companion_wormhole").new(G,E)
    local storage=Storage.new(G,E)
    local nextgen=Nextgen.new(G,E,Storage)
    local places=Places.new(G,E)
    E.visit_start=places.start;E.visit_progress=places.progress
    E.set_home=places.set_home;E.place_target=places.target
    function E.begin(a,q,r)
        if nextgen.can_handle(q.op) then return nextgen.start(a,q,r) end
        return (Storage.ops[q.op] and storage.start or native.start)(a,q,r)
    end
    function E.progress(a,q,r)
        if nextgen.can_handle(q.op) then return nextgen.step(a,q,r) end
        return (Storage.ops[q.op] and storage.progress or native.progress)(a,q,r)
    end
    E.start=E.begin
    E.step=E.progress
    E.query=native.query
    E.search_point=perception.point
    E.search_arrived=perception.arrived
    function E.health_ratio(a)
        local h=a and a:IsValid() and a.components and a.components.health
        if not h or not h.GetPercent then return 1 end
        return h:GetPercent()
    end
    local REFLEX_LIGHTS={"minerhat","molehat","lantern","torch","lighter"}
    local LIGHT_SET={minerhat=true,molehat=true,lantern=true,torch=true,lighter=true}
    local FIRE_SOURCES={firepit=true,campfire=true,coldfire=true,coldfirepit=true,nightlight=true,dwarfstar=true}
    local function item_usable(item)
        if not item or not item:IsValid() then return false end
        local c=item.components or {}
        if c.fueled and c.fueled.GetPercent and c.fueled:GetPercent()<=(item.prefab=="torch" and 0 or 0.02) then return false end
        if c.finiteuses and c.finiteuses.GetPercent and c.finiteuses:GetPercent()<=0 then return false end
        return true
    end
    -- Native torchfire creates an independent child light. Away from a real
    -- player that child sleeps even while the companion is awake. The native
    -- unequip / depletion handlers remove it and still control fuel and range.
    local function has_equipped_light(a)
        local inv=a and a.components and a.components.inventory
        if not inv or not inv.GetEquippedItem then return false end
        for _,slot in ipairs({G.EQUIPSLOTS.HEAD,G.EQUIPSLOTS.HANDS}) do
            local item=inv:GetEquippedItem(slot)
            if item and LIGHT_SET[item.prefab] and item_usable(item) then return true,item end
        end
        return false,nil
    end
    local function find_carried_light(a)
        local inv=a and a.components and a.components.inventory
        if not inv then return nil end
        local stores={inv}
        local ov=inv.GetOverflowContainer and inv:GetOverflowContainer()
        if ov then stores[#stores+1]=ov end
        for _,prefab in ipairs(REFLEX_LIGHTS) do
            for _,store in ipairs(stores) do
                for _,item in pairs(store.itemslots or store.slots or {}) do
                    if item and item:IsValid() and item.prefab==prefab and item_usable(item) then return item end
                end
            end
        end
        return nil
    end
    local function find_lit_fire(a,max_dist)
        local x,z=E.position(a)
        local best,best_d=nil,max_dist*max_dist
        for _,e in ipairs(G.TheSim:FindEntities(x,0,z,max_dist,nil,{"INLIMBO","FX","DECOR"})) do
            if e and e:IsValid() and FIRE_SOURCES[e.prefab] then
                local f=e.components and e.components.fueled
                local lit=(not f) or (f.GetPercent and f:GetPercent()>0.02)
                if lit then
                    keep_fire_light_awake(e)
                    local ex,ez=E.position(e)
                    local d=(ex-x)^2+(ez-z)^2
                    if d<best_d then best,best_d={x=ex,z=ez,dist=math.sqrt(d)},d end
                end
            end
        end
        return best
    end
    -- A nearby teammate is a last resort when a torch cannot be made.
    -- Use only visible live teammates of the same owner, never the spectator.
    local function ally_light(a,r)
        if not (r and r.portal_auto and a._jev_companion_owner and (not r.is_self or E.is_host_manager(a))) then return end
        local x,z=E.position(a)
        local radius=26
        local best,limit=nil,radius*radius
        for _,b in ipairs(G.TheSim:FindEntities(x,0,z,radius,nil,{"INLIMBO","FX","DECOR","playerghost"})) do
            if b~=a and b._jev_companion_owner==a._jev_companion_owner and b:IsValid() and not E.dead(b) then
                local lit,item=has_equipped_light(b)
                if lit and item.prefab=="torch" and b.LightWatcher and b.LightWatcher:IsInLight() then
                    local bx,bz=E.position(b)
                    local d=(bx-x)^2+(bz-z)^2
                    if d<limit then
                        local clear=true
                        for i=1,16 do
                            if not E.valid_point(a,x+(bx-x)*i/16,z+(bz-z)*i/16,radius) then clear=false;break end
                        end
                        if clear then best,limit={x=bx,z=bz,dist=math.sqrt(d)},d end
                    end
                end
            end
        end
        return best
    end
    function E.portal_light(p)
        if not find_lit_fire(p,3.5) or not G.TheSim.GetLightAtPoint then return false end
        local x,z=E.position(p)
        return G.TheSim:GetLightAtPoint(x,0,z)>((G.TUNING and G.TUNING.DARK_CUTOFF) or .1)
    end
    function E.darkness_reflex(a,now,r)
        if not a or not a:IsValid() or E.dead(a) then return false end
        if (a.HasTag and a:HasTag("sleeping"))
            or (a.sleepingbag~=nil and a.sleepingbag:IsValid()
                and a.sleepingbag.components and a.sleepingbag.components.sleepingbag
                and a.sleepingbag.components.sleepingbag.sleeper==a)
            or (r and r.active and r.active.op=="sleep_in_tent" and r.active.sleeping) then
            if r then r._dark_seek=nil end
            return false
        end
        local state=G.TheWorld and G.TheWorld.state or {}
        local is_night=state.isnight==true
        local is_day=state.isday==true
        local is_dusk=state.isdusk==true
        local is_fullmoon=state.isfullmoon==true
        local lw=a.LightWatcher
        local lw_dark=lw and lw.IsInLight and lw:IsInLight()==false or false
        local near_fire=find_lit_fire(a,5.5)~=nil
        local inv=a.components and a.components.inventory

        -- DST may auto-equip a ground torch on pickup. Adopt that one item
        -- only while the matching autonomous collect action is in flight.
        local q=r and r.active
        if r and r.portal_auto and not r.is_self and q and q.op=="collect" and q.product=="torch"
                and (is_day or is_dusk) and not lw_dark and inv and inv.GetEquippedItem then
            local hand=inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)
            if hand and hand.prefab=="torch" and q.args and hand.GUID==q.args.target_guid then
                r._reflex_light_item=hand
            end
        end
        -- Auto-stow reflex-equipped handheld light during day/dusk or near a stable fire light.
        local prev=r and r._reflex_light_item
        if prev and (not prev:IsValid() or not (inv and inv:IsItemEquipped(prev))) then
            if r then r._reflex_light_item=nil;r._reflex_light_safe_at=nil end
            prev=nil
        end
        if prev then
            if is_day or is_dusk or (near_fire and not lw_dark) then
                if not r._reflex_light_safe_at then
                    r._reflex_light_safe_at=now+((is_day or is_dusk) and 0.5 or 2.0)
                elseif now>=r._reflex_light_safe_at then
                    if prev.prefab=="torch" or prev.prefab=="lantern" or prev.prefab=="lighter" then
                        Storage.stow(a,prev)
                    end
                    r._reflex_light_item=nil;r._reflex_light_safe_at=nil
                end
            else
                r._reflex_light_safe_at=nil
            end
        end

        local in_dark=lw_dark or (is_night and not is_fullmoon and not near_fire)
        if not in_dark then
            if r then r._dark_seek=nil end
            return false
        end
        if now<(r and r._next_dark_check or 0) then return r and r._dark_seek==true end
        if r then r._next_dark_check=now+0.3 end

        local equipped_light,equipped_item=has_equipped_light(a)
        if equipped_light then
            keep_torch_light_awake(equipped_item)
            -- Recreate the native child light once if an already equipped torch
            -- stays dark across multiple server samples. Never consume a spare.
            if r and not r.is_self and equipped_item.prefab=="torch" and lw_dark then
                if r._dark_torch~=equipped_item then
                    r._dark_torch=equipped_item
                    r._torch_retry_at=now+0.6
                elseif r._torch_retry_at and now>=r._torch_retry_at then
                    r._torch_retry_at=nil
                    local stowed=Storage.stow(a,equipped_item)
                    if stowed then
                        inv:Equip(equipped_item)
                        keep_torch_light_awake(equipped_item)
                    end
                    if trace then trace("darkness_reflex_relight",{buddy_guid=a.GUID,
                        stowed=stowed,equipped=inv:IsItemEquipped(equipped_item)}) end
                end
            elseif r then
                r._dark_torch=nil
                r._torch_retry_at=nil
            end
            if r then r._dark_seek=nil end
            return false
        end

        -- Priority 1: equip carried light (minerhat > molehat > lantern > torch > lighter).
        local light_item=find_carried_light(a)
        if light_item and inv then
            inv:Equip(light_item)
            if inv:IsItemEquipped(light_item) then keep_torch_light_awake(light_item) end
            if r then r._reflex_light_item=light_item;r._reflex_light_safe_at=nil;r._dark_seek=nil end
            if trace then trace("darkness_reflex_equip",{buddy_guid=a.GUID,prefab=light_item.prefab}) end
            return false
        end

        -- Priority 2: emergency craft a torch if cutgrass>=2 and twigs>=2.
        local builder=a.components and a.components.builder
        if builder and E.count(a,"cutgrass")>=2 and E.count(a,"twigs")>=2 and now>=(r and r._next_dark_craft or 0) then
            local recipe=(G.GetValidRecipe and G.GetValidRecipe("torch")) or (G.AllRecipes and G.AllRecipes["torch"])
            local has_ing=recipe and ((builder.HasIngredients and builder:HasIngredients(recipe)==true)
                or (builder.CanBuild and builder:CanBuild("torch")==true))
            if recipe and has_ing then
                if r then r._next_dark_craft=now+1.5 end
                local built=false
                if builder.DoBuild then
                    built=builder:DoBuild("torch")==true
                end
                if not built and builder.MakeRecipe then
                    built=builder:MakeRecipe(recipe,nil,0,nil)==true
                end
                local eq_ok,eq_item=has_equipped_light(a)
                local crafted=eq_ok and eq_item or find_carried_light(a)
                if crafted and inv then
                    if not eq_ok then inv:Equip(crafted) end
                    if inv:IsItemEquipped(crafted) then keep_torch_light_awake(crafted) end
                    if r then r._reflex_light_item=crafted;r._reflex_light_safe_at=nil;r._dark_seek=nil end
                end
                if trace then trace("darkness_reflex_craft_torch",{buddy_guid=a.GUID,built=built,equipped=crafted~=nil}) end
                return not crafted
            end
        end

        -- Priority 3: seek nearest lit fire source within 18 units.
        local fire=find_lit_fire(a,18)
        if fire and fire.dist>3.5 then
            if r then r._dark_seek=true end
            E.move(a,fire.x,fire.z)
            if trace then trace("darkness_reflex_seek_fire",{buddy_guid=a.GUID,dist=round(fire.dist)}) end
            return true
        end
        if not fire and is_night and not is_fullmoon then
            local ally=ally_light(a,r)
            if ally and ally.dist>1.25 then
                r._dark_seek=true
                E.move(a,ally.x,ally.z)
                return true
            end
        end
        if r then r._dark_seek=nil end
        return false
    end
    -- Wigfrid guards the team and intercepts hounds. Abigail initiates hunts.
    local guard_hounds={hound=true,icehound=true,firehound=true,mutatedhound=true}
    local guard_score,arm_guard
    local THREAT_RADIUS=24
    local DOG_CONTACT=5
    local function escorted_buddy(r,a)
        local owner=r.player
        return not r.is_self and r.portal_auto and not r.lease_expired and owner and owner~=a
            and owner.prefab=="wendy" and owner.userid and a._jev_companion_owner==owner.userid
            and a._jev_companion_slot and not a._jev_companion_slot.host_manager
            and E.is_host_manager(owner)
    end
    local function hound_defense(r,a,now,escort)
        -- Only counter actual attackers. Host and companions keep separate leases.
        if E.dead(a) or E.casting_sister(a) then return end
        local c=a.components
        if not c.inventory or not c.combat or not c.health or (c.health.currenthealth or 0)<60
            or E.health_ratio(a)<.5 or not c.hunger or c.hunger.current<=5 then return end
        if c.temperature then
            local temp=c.temperature:GetCurrent()
            if temp<=5 or temp>=65 then return end
        end
        local inv=c.inventory
        local head=inv:GetEquippedItem(G.EQUIPSLOTS.HEAD)
        local armor=head and head.prefab=="footballhat" and head:IsValid() and head.components.armor
        local protected=armor and armor:GetPercent()>0
        if escort and not protected then return end
        local min_damage=protected and 27 or 34
        if guard_score(inv:GetEquippedItem(G.EQUIPSLOTS.HANDS))<min_damage
            and not inv:FindItem(function(i) return guard_score(i)>=min_damage end) then return end
        if now>=(r.solo_guard_scan or 0) then
            r.solo_guard_scan=now+.25
            r.solo_dog=nil
            local threats=E.threats(a,r)
            local best,candidate
            for _,t in ipairs(threats) do
                -- Mixed waves (especially fire hounds) keep the normal escape path.
                if t.prefab~="hound" then return end
                local e=t.targeting_buddy and G.Ents[t.guid]
                if e and e:IsValid() and c.combat:CanTarget(e) and not c.combat:IsAlly(e) then
                    local dist=E.distance(a,e)
                    if not best or dist<best then best=dist;candidate=e end
                end
            end
            r.solo_dog=candidate
            r.solo_pack=#threats
        end
        local dog=r.solo_dog
        if not dog or not dog:IsValid() or not dog.components.combat or dog.components.combat.target~=a
            or not dog.components.health or dog.components.health:IsDead() then return end
        if r.solo_pack>1 then
            if not protected or r.solo_pack>4 then return end
            if escort then
                local owner=r.player
                if not owner:IsValid() or E.dead(owner) or E.distance(a,owner)>10 then return end
                local bond=owner.components.ghostlybond
                local pet=bond and bond.summoned and bond.ghost
                if not pet or not pet:IsValid() or pet._playerlink~=owner or pet._is_transparent
                    or not pet.components.health or pet.components.health:GetPercent()<.35
                    or E.distance(a,pet)>12 then return end
            else
                local bond=c.ghostlybond
                if not cover_ready(r,a,bond and bond.ghost) then return end
            end
        end
        local distance=E.distance(a,dog)
        if distance>7 and not protected then return end
        local hold=distance>7
        if G.TheWorld.state.isnight and not G.TheWorld.state.isfullmoon then
            local fire=find_lit_fire(a,8)
            if not fire or fire.dist>2.5 then return end
            local x,z=E.position(dog)
            hold=distance>2.5 or (x-fire.x)^2+(z-fire.z)^2>2.5^2
            if hold and not protected then return end
        end
        -- Stay beside the light while an incoming attacker closes the gap.
        r.hold_dog=hold and dog or nil
        return dog
    end
    -- Optional guard interrupts unlock from actual progress, never from world age.
    -- A planned hunt stays on the task board and uses its own combat checks.
    local function guard_ready(a)
        local pot=a._jev_guard_pot and G.Ents[a._jev_guard_pot]
        local c=a.components
        if not a._jev_guard_fed or not pot or not pot:IsValid() or pot:HasTag("burnt")
            or pot:HasTag("INLIMBO") or not pot.components.stewer
            or E.health_ratio(a)<.65 or not c.hunger or not c.hunger.max
            or c.hunger.current<.5*c.hunger.max or not c.inventory then return false end
        local inv=c.inventory
        local function weapon(i)
            return i and (i.prefab=="spear_wathgrithr" or i.prefab=="hambat") and guard_score(i)>=50
        end
        local function helmet(i)
            if not i or i.prefab~="wathgrithrhat" or not i:IsValid() or not i.components.equippable then return false end
            local armor=i.components.armor
            return armor and armor:GetPercent()>0
        end
        return (weapon(inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)) or inv:FindItem(weapon))
            and (helmet(inv:GetEquippedItem(G.EQUIPSLOTS.HEAD)) or inv:FindItem(helmet))
    end
    local function wicker_guard(r,a,now)
        if not r.host_return or r.lease_expired or a~=r.player or not E.is_host_manager(a)
            or E.dead(a) or (r.active and (r.active.op=="kite_to_landmark" or r.active.op=="attack"
            or r.active.op=="equip")) then return end
        local c=a.components
        local inv=c.inventory
        if not inv or not c.combat or E.health_ratio(a)<.5 or (c.health.currenthealth or 0)<60
            or (c.temperature and (c.temperature:GetCurrent()<=5 or c.temperature:GetCurrent()>=65)) then return end
        if now>=(r.wicker_scan or 0) then
            r.wicker_scan=now+.2
            r.wicker_dog=nil
            local threats=E.threats(a,r)
            if #threats==0 or #threats>2 then return end
            local best,dist
            for _,t in ipairs(threats) do
                if t.prefab~="hound" then return end
                local e=t.targeting_buddy and G.Ents[t.guid]
                if e and e:IsValid() and c.combat:CanTarget(e) and not c.combat:IsAlly(e) then
                    local d=E.distance(a,e)
                    if not dist or d<dist then best,dist=e,d end
                end
            end
            if not best then return end
            local x,z=E.position(a)
            local entities=G.TheSim:FindEntities(x,0,z,20,nil,{"INLIMBO","FX","DECOR"})
            if perception.herd_exit(a,threats,entities,r.escape) then return end
            r.wicker_dog,r.wicker_pack=best,#threats
        end
        local dog=r.wicker_dog
        if not dog or not dog:IsValid() or not dog.components.combat or dog.components.combat.target~=a
            or not dog.components.health or dog.components.health:IsDead() then return end
        local function helmet(i)
            local armor=i and i.prefab=="footballhat" and i:IsValid() and i.components.armor
            return armor and armor:GetPercent()>0
        end
        local head=inv:GetEquippedItem(G.EQUIPSLOTS.HEAD)
        local hat=helmet(head) and head or inv:FindItem(helmet)
        local power=guard_score(inv:GetEquippedItem(G.EQUIPSLOTS.HANDS))
        for _,i in ipairs(inv:FindItems(function(v) return guard_score(v)>0 end)) do
            power=math.max(power,guard_score(i))
        end
        -- A weapon alone is an option against one ordinary dog. Do not
        -- exchange a light for a weapon out in the dark.
        if power<27 or (not hat and (power<50 or E.health_ratio(a)<.75)) then return end
        if r.wicker_pack>1 and (not hat or hat.components.armor:GetPercent()<.3 or power<50) then return end
        local distance=E.distance(a,dog)
        r.hold_dog=distance>4 and dog or nil
        if G.TheWorld.state.isnight and not G.TheWorld.state.isfullmoon then
            local fire=find_lit_fire(a,8)
            if not fire or fire.dist>2.5 then return end
            local x,z=E.position(dog)
            if distance>2.5 or (x-fire.x)^2+(z-fire.z)^2>2.5^2 then r.hold_dog=dog end
        end
        if hat and hat~=head then
            inv:Equip(hat)
            if inv:GetEquippedItem(G.EQUIPSLOTS.HEAD)~=hat then return end
        end
        return dog
    end
    local function guard_helmet(i)
        if not i or not i:IsValid() or not i.components.equippable or not i.components.armor then return false end
        return (i.prefab=="wathgrithr_improvedhat" or i.prefab=="wathgrithrhat" or i.prefab=="footballhat")
            and i.components.armor:GetPercent()>0
    end
    local function best_guard_helmet(inv)
        local head=inv:GetEquippedItem(G.EQUIPSLOTS.HEAD)
        local function by_name(name)
            if head and head.prefab==name and guard_helmet(head) then return head end
            return inv:FindItem(function(i) return i.prefab==name and guard_helmet(i) end)
        end
        return by_name("wathgrithr_improvedhat") or by_name("wathgrithrhat") or by_name("footballhat")
    end
    local function wathgrithr_solo_guard(r,a,now)
        if r.lease_expired or E.dead(a) or (r.active and (r.active.op=="kite_to_landmark"
            or r.active.op=="attack" or r.active.op=="equip")) then return end
        local c=a.components
        local inv=c.inventory
        if not inv or not c.combat or not c.health or (c.health.currenthealth or 0)<50
            or E.health_ratio(a)<.25 or not c.hunger or c.hunger.current<=5 then return end
        if c.temperature then
            local temp=c.temperature:GetCurrent()
            if temp<=2 or temp>=65 then return end
        end
        if now>=(r.wig_guard_scan or 0) then
            r.wig_guard_scan=now+.2
            r.wig_dog=nil
            local threats=E.threats(a,r)
            if #threats==0 or #threats>3 then return end
            local best,dist,dogs=nil,nil,0
            for _,t in ipairs(threats) do
                -- Only intercept ordinary and winter hounds; yield on firehounds or other active attackers.
                if t.prefab=="firehound" then return end
                if t.prefab~="hound" and t.prefab~="icehound" then
                    if t.targeting_buddy then return end
                else
                    dogs=dogs+1
                    local e=t.targeting_buddy and G.Ents[t.guid]
                    if e and e:IsValid() and c.combat:CanTarget(e) and not c.combat:IsAlly(e) then
                        local d=E.distance(a,e)
                        if not dist or d<dist then best,dist=e,d end
                    end
                end
            end
            if not best or dogs==0 then return end
            r.wig_dog,r.wig_pack=best,dogs
        end
        local dog=r.wig_dog
        if not dog or not dog:IsValid() or not dog.components.combat or dog.components.combat.target~=a
            or not dog.components.health or dog.components.health:IsDead() then return end
        local head=inv:GetEquippedItem(G.EQUIPSLOTS.HEAD)
        local hat=best_guard_helmet(inv)
        local power=guard_score(inv:GetEquippedItem(G.EQUIPSLOTS.HANDS))
        for _,i in ipairs(inv:FindItems(function(v) return guard_score(v)>0 end)) do
            power=math.max(power,guard_score(i))
        end
        if power<27 or (not hat and (power<50 or E.health_ratio(a)<.5)) then return end
        if r.wig_pack>1 and (not hat or hat.components.armor:GetPercent()<.2 or power<34) then return end
        if r.wig_pack>2 and (not hat or hat.components.armor:GetPercent()<.2 or power<50 or E.health_ratio(a)<.25) then return end
        local distance=E.distance(a,dog)
        r.hold_dog=distance>4 and dog or nil
        if G.TheWorld.state.isnight and not G.TheWorld.state.isfullmoon then
            local fire=find_lit_fire(a,8)
            if not fire or fire.dist>2.5 then return end
            local x,z=E.position(dog)
            if distance>2.5 or (x-fire.x)^2+(z-fire.z)^2>2.5^2 then r.hold_dog=dog end
        end
        if hat and hat~=head then
            inv:Equip(hat)
            if inv:GetEquippedItem(G.EQUIPSLOTS.HEAD)~=hat then return end
        end
        return dog
    end
    -- A personal counter is independent of camp meals and escort assignments.
    -- Only act for a managed actor and against enemies already targeting it.
    local function ice_safe(a)
        local cold=a.components.freezable
        if not cold then return true end
        return cold.ResolveResistance and (cold.coldness or 0)+2<cold:ResolveResistance()
    end
    local function fire_clear(a,e)
        local x,z=E.position(e)
        for _,v in ipairs(G.TheSim:FindEntities(x,0,z,12,nil,{"INLIMBO","FX","DECOR"})) do
            if v~=a and v~=e and (v:HasTag("player") or v:HasTag("structure")
                or v:HasTag("farmplant") or v._jev_companion_owner
                or v.prefab=="houndfire" or v.components.burnable) then return false end
        end
        return true
    end
    local function escape_lane(a,pack)
        local x,z=E.position(a)
        local u,v=0,0
        for _,t in ipairs(pack) do
            local d=math.max(.01,math.sqrt((x-t.x)^2+(z-t.z)^2))
            u,v=u+(x-t.x)/d,v+(z-t.z)/d
        end
        local n=math.sqrt(u*u+v*v)
        if n<.1 or not G.TheWorld.Map then return false end
        u,v=u/n,v/n
        for _,t in ipairs(pack) do
            if (x-t.x)*u+(z-t.z)*v<0 then return false end
        end
        for j=1,5 do
            if not E.valid_point(a,x+j*u,z+j*v,6) then return false end
        end
        local pf=G.TheWorld.Pathfinder
        if pf and not pf:IsClear(x,0,z,x+5*u,0,z+5*v,a.components.locomotor and a.components.locomotor.pathcaps) then
            return false
        end
        -- One bounded sidestep per overlapping wind-up. Prefer an oblique
        -- lane where distance from every attacker is non-decreasing.
        for _,side in ipairs({.6,-.6,0}) do
            local f=side==0 and 1 or .8
            local dx,dz=f*u-side*v,f*v+side*u
            local safe=true
            for _,t in ipairs(pack) do
                if (x-t.x)*dx+(z-t.z)*dz<0 then safe=false end
            end
            local px,pz=x+dx*2.5,z+dz*2.5
            if safe and E.valid_point(a,px,pz,3) and E.valid_point(a,x+dx,z+dz,3)
                and (not pf or pf:IsClear(x,0,z,px,0,pz,a.components.locomotor and a.components.locomotor.pathcaps)) then
                return {x=px,z=pz}
            end
        end
        return false
    end
    -- Trace changes in the shared counter, not every server tick. A hold
    -- is not a hit: the target must still approach and keep its aggro.
    local function dog_decision(r,a,dog,now,reason,count)
        if not trace then return end
        local last=r.dog_decision
        if last and last.guid==dog.GUID and last.reason==reason and now-last.time<5 then return end
        r.dog_decision={guid=dog.GUID,reason=reason,time=now}
        trace("guard_hound_decision",{buddy_guid=a.GUID,target_guid=dog.GUID,prefab=dog.prefab,
            distance=E.distance(a,dog),reason=reason,threats=count,hunger=a.components.hunger and a.components.hunger.current})
    end
    -- Only counter a nightmare that has actually caught the managed actor.
    -- A shadow can teleport after a hit. Never follow it across the map.
    local function shadow_contact(r,a,e,now)
        local d=E.distance(a,e)
        if d<=4 then return true end
        -- Our own sidestep may briefly move us out of contact. Allow one
        -- follow-up only while the same attacker is still at its wind-up spot.
        local w=r.shadow_window
        if d>6 or not w or w.guid~=e.GUID or not w.opening or now>w.opening then return false end
        local x,z=E.position(e)
        return (x-w.attack_x)^2+(z-w.attack_z)^2<=1
    end
    local function shadow_counter(r,a,now,entities,enemy)
        local c=a.components
        local inv=c.inventory
        local q=r.active
        local ec=enemy.components
        if not inv or not c.hunger or c.hunger.current<=0 or E.health_ratio(a)<.6
            or (c.health.currenthealth or 0)<75 or c.health.takingfiredamage
            or not ec.health or ec.health:IsDead() or not c.combat:CanTarget(enemy)
            or (c.combat.IsAlly and c.combat:IsAlly(enemy))
            or (q and q.op~="move" and q.op~="search" and q.op~="visit_building")
            or (enemy.sg and (enemy.sg:HasStateTag("noattack") or enemy.sg:HasStateTag("hit")
                or enemy.sg:HasStateTag("teleporting"))) then return end
        if c.temperature then
            local t=c.temperature:GetCurrent()
            if t<=5 or t>=65 then return end
        end
        local pack=E.threats(a,r,false,entities)
        if #pack~=1 or pack[1].guid~=enemy.GUID or not pack[1].targeting_buddy then return end
        local hat=best_guard_helmet(inv)
        if not hat or hat.components.armor:GetPercent()<.3 then return end
        local function weapon(i) return guard_score(i)>=34 end
        if not weapon(inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)) and not inv:FindItem(weapon) then return end
        local window=r.shadow_window
        if window and now>=window.retry then window=nil;r.shadow_window=nil end
        local x,z=E.position(a)
        if window and (now>=window.until_time or window.guid~=enemy.GUID
            or (x-window.x)^2+(z-window.z)^2>6^2) then return end
        local lane=escape_lane(a,pack)
        if not lane then return end
        if not perception.clear_dodge(a,lane,G.TheSim:FindEntities(x,0,z,12,nil,{"INLIMBO","FX","DECOR"})) then return end
        local state=G.TheWorld.state
        if state.isnight and not state.isfullmoon then
            local fire=find_lit_fire(a,8)
            local ex,ez=E.position(enemy)
            if not fire or fire.dist>2.5 or (ex-fire.x)^2+(ez-fire.z)^2>2.5^2
                or (lane.x-fire.x)^2+(lane.z-fire.z)^2>2.5^2 then return end
        end
        if inv:GetEquippedItem(G.EQUIPSLOTS.HEAD)~=hat then
            inv:Equip(hat)
            if inv:GetEquippedItem(G.EQUIPSLOTS.HEAD)~=hat then return end
        end
        if not arm_guard(a,r,now) or not weapon(inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)) then return end
        if not window then
            local limit=c.hunger.current<=10 and 4 or 10
            window={guid=enemy.GUID,x=x,z=z,until_time=now+limit,retry=now+limit+4}
            r.shadow_window=window
        end
        if enemy.sg and enemy.sg:HasStateTag("attack") then
            if not window.step then
                window.step=lane
                window.attack_x,window.attack_z=E.position(enemy)
                window.opening=now+1.8
            end
        else
            window.step=nil
        end
        return enemy
    end
    local function personal_guard(r,a,now)
        if not a or r.lease_expired or not a.components.combat or not a.components.health or E.dead(a)
            or not G.TheWorld or not G.TheWorld.state then return end
        local state=G.TheWorld.state
        if not (state.isday or state.isdusk or state.isnight) then return end
        if r.is_self then
            if not r.host_return or a~=r.player or not E.is_host_manager(a) then return end
        elseif not r.portal_auto or a==r.player or not a._jev_companion_owner
            or (r.player and a._jev_companion_owner~=r.player.userid) then return end
        if E.casting_sister(a) then return end
        if not r.guard_enemy and now<(r.personal_dog_scan or 0) then return nil,r.dog_yield end
        r.personal_dog_scan=now+.2
        r.dog_yield=nil
        local x,z=E.position(a)
        local c=a.components
        local wait=r.dog_wait
        if wait and now>=wait.retry then r.dog_wait=nil;wait=nil end
        local escaping=r.escape and r.escape.threat_prefab=="hound" and not r.escape.fire
        local destination=escaping and r.escape.destination
        local refuge=type(destination)=="string" and (destination:match("^herd:") or destination:match("^hound_trap:"))
        -- Use the same scan as evasion from the very first sighting. Otherwise
        -- a dog beyond melee range can keep driving the runner off course.
        local entities=G.TheSim:FindEntities(x,0,z,THREAT_RADIUS,{"_combat"},{"INLIMBO","player","playerghost"})
        local best,score,windups,shadow=nil,nil,0,nil
        for _,e in ipairs(entities) do
            local ec=e.components
            if personal_shadow(e) and e:IsValid() and ec.combat and ec.combat.target==a
                and shadow_contact(r,a,e,now) then
                shadow=e
            elseif not state.isnight and guard_hounds[e.prefab] and e:IsValid() and ec.combat and ec.combat.target==a
                and not (ec.follower and ec.follower.leader) and ec.health and not ec.health:IsDead()
                and c.combat:CanTarget(e) and not (c.combat.IsAlly and c.combat:IsAlly(e)) then
                local d=E.distance(a,e)
                if d<3.5 and e.sg and e.sg:HasStateTag("attack") then windups=windups+1 end
                -- Finish the near attacker first. Prefer a non-explosive target at similar range.
                local cost=d+(e.prefab=="hound" and 0 or .8)-(r.guard_enemy==e and .5 or 0)
                -- A previous distant target must never outrank a dog in reach.
                if d>DOG_CONTACT then cost=cost+THREAT_RADIUS end
                if d<=THREAT_RADIUS and (not score or cost<score) then best,score=e,cost end
            end
        end
        if shadow then
            local target=shadow_counter(r,a,now,entities,shadow)
            r.dog_yield=not target
            return target,not target
        end
        if state.isnight then return end
        if not best then
            if wait and r.guard_enemy and r.guard_enemy.GUID==wait.guid and r.guard_enemy:IsValid() then
                dog_decision(r,a,r.guard_enemy,now,"no_longer_targeted")
                return nil,true
            end
            return
        end
        local pack=E.threats(a,r,false,entities)
        local function evade(reason)
            dog_decision(r,a,best,now,reason,#pack)
            r.dog_yield=true
            return nil,true
        end
        local distance=E.distance(a,best)
        local approaching=distance>DOG_CONTACT
        local special=false
        for _,t in ipairs(pack) do
            if not guard_hounds[t.prefab] then return evade("mixed_threats") end
            if t.prefab~="hound" then special=true end
            if approaching and not t.targeting_buddy then return evade("other_hostiles") end
        end
        if #pack==0 then return evade("unconfirmed") end
        if approaching then
            if special then return evade("special_at_range") end
            if refuge then return evade("diversion") end
            if wait and (wait.guid~=best.GUID or now>=wait.deadline) then return evade("approach_stalled") end
        end
        local lane
        if #pack>1 or special then
            lane=escape_lane(a,pack)
            if not lane or (windups>=2 and (#pack>3 or special)) then return evade("unsafe_pack") end
        end
        if #pack>3 then
            if not special and #pack==4 and managed_wendy(r,a) and r.is_self then
                return -- established group defence with Abigail
            end
            return evade("outnumbered")
        end
        local inv=c.inventory
        local q=r.active
        if not inv or not c.hunger or c.hunger.current<=5
            or (q and (q.op=="eat" or q.op=="attack" or q.op=="equip" or q.op=="kite_to_landmark")) then
            if special or approaching then return evade((not c.hunger or c.hunger.current<=5) and "hungry" or "busy") end
            return
        end
        if c.temperature then
            local temp=c.temperature:GetCurrent()
            if temp<=5 or temp>=65 then return evade("temperature") end
        end
        local demanding=special or #pack==3
        local hat=best_guard_helmet(inv)
        local function armed(minimum)
            local function enough(i) return guard_score(i)>=minimum end
            return enough(inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)) or inv:FindItem(enough)
        end
        local protected=hat and hat.components.armor:GetPercent()>=(demanding and .5 or .3)
        local solo=#pack==1 and not special and best.prefab=="hound"
        local improvised=solo and (not protected or not armed(34))
        if improvised then
            -- One ordinary pursuer only. Recheck the exit and health on every
            -- beat; the first sign of a pack cancels this tool-only option.
            if E.health_ratio(a)<.8 or (c.health.currenthealth or 0)<90 or c.hunger.current<20
                or not armed(27) then
                if approaching then return evade("insufficient_for_tool_counter") end
                return
            end
            lane=escape_lane(a,pack)
            if not lane then return evade("no_exit") end
        elseif E.health_ratio(a)<(demanding and .75 or .5) or not protected
            or not armed(demanding and 50 or 34) then
            if demanding or approaching then return evade("health_or_gear") end
            return
        end
        if best.prefab=="firehound" and (#pack>1 or not fire_clear(a,best)) then return evade("fire_risk") end
        if best.prefab=="icehound" and not ice_safe(a) then return evade("freeze_risk") end
        if approaching then
            if not lane and not escape_lane(a,pack) then return evade("no_exit") end
            if not wait then
                local nearby=G.TheSim:FindEntities(x,0,z,20,nil,{"INLIMBO","FX","DECOR"})
                if perception.herd_exit(a,pack,nearby,nil) then return evade("herd_route") end
            end
        end
        if hat and inv:GetEquippedItem(G.EQUIPSLOTS.HEAD)~=hat then
            inv:Equip(hat)
            if inv:GetEquippedItem(G.EQUIPSLOTS.HEAD)~=hat then return evade("helmet_failed") end
        end
        if approaching then
            if not arm_guard(a,r,now) then return evade("weapon_failed") end
            -- Renew only on real progress. Cap the entire approach, then
            -- allow an escape leg before considering another hold.
            if not wait then
                r.dog_wait={guid=best.GUID,distance=distance,deadline=now+1.5,limit=now+4,retry=now+6}
            elseif distance<=wait.distance-1 then
                wait.distance=distance
                wait.deadline=math.min(wait.limit,now+1.5)
            end
            r.dog_step=nil
            dog_decision(r,a,best,now,"hold",#pack)
            return best,false,true
        end
        if lane and windups>=(improvised and 1 or 2) then
            if r.dog_step and now>r.dog_step.until_time+1 then return evade("step_stalled") end
            if not r.dog_step then
                lane.until_time=now+.32
                r.dog_step=lane
            end
        elseif not r.dog_step or now>=r.dog_step.until_time or (solo and not improvised) then
            r.dog_step=nil
        end
        dog_decision(r,a,best,now,r.dog_step and "dodge" or "counter",#pack)
        return best
    end
    function E.guard_target(r,now)
        local a=r.buddy
        local dog,unsafe,hold=personal_guard(r,a,now)
        if dog then r.hold_dog=hold and dog or nil;return dog end
        r.dog_step=nil
        if unsafe then return end
        if a and r.is_self and a.prefab=="wickerbottom" then return wicker_guard(r,a,now) end
        if a and (r.is_self or a==r.player) and a.prefab=="wathgrithr" then return wathgrithr_solo_guard(r,a,now) end
        if a and r.is_self and managed_wendy(r,a) then return hound_defense(r,a,now,false) end
        if a and escorted_buddy(r,a) and a.prefab~="wathgrithr" then
            return hound_defense(r,a,now,true)
        end
        if not a or a.prefab~="wathgrithr" or not r.portal_auto or r.is_self or a==r.player
            or not a._jev_companion_owner or E.dead(a) or not a.components.combat then return end
        local ready
        local can_counter
        r.frog_equip=nil
        local function counter_frog(e)
            if e.components.combat.target~=a or E.distance(a,e)>8 then return false end
            if can_counter~=nil then return can_counter end
            can_counter=false
            local inv=a.components.inventory
            local q=r.active
            local state=G.TheWorld.state
            if not inv or not (state.isday or state.isdusk) or state.isnight
                or (q and (q.op=="attack" or q.op=="eat" or q.op=="cook_meal")) then
                return false
            end
            local function usable(i) return guard_score(i)>=27 end
            if not usable(inv:GetEquippedItem(G.EQUIPSLOTS.HANDS))
                and not (inv.FindItem and inv:FindItem(usable)) then return false end
            for _,threat in ipairs(E.threats(a,r)) do
                if threat.prefab~="frog" then return false end
            end
            -- Finish equipping a usable hunting tool before taking the next
            -- swing. A normal axe or pick isn't marked combat_gear by DST.
            if q and q.op=="equip" then
                if q.item_guid and G.Ents and usable(G.Ents[q.item_guid]) then
                    r.frog_equip=q
                    r.guard_scan=nil
                end
                return false
            end
            can_counter=true
            return true
        end
        local function eligible(e,radius)
            if not e or not e:IsValid() or e==a or e==r.player or e._jev_companion_owner
                or e:HasTag("player") or e:HasTag("playerghost") or e:HasTag("INLIMBO")
                or e:HasTag("companion") or NON_THREAT_ALLY[e.prefab] or E.distance(a,e)>radius then return end
            local c=e.components
            if not c.combat or not c.health or c.health:IsDead()
                or (c.follower and c.follower.leader) or not a.components.combat:CanTarget(e) then return end
            if boss(e) or personal_shadow(e) or e.prefab=="killerbee" then return end
            -- The explicit attack rechecks the herd on every swing. Do not let
            -- the automatic guard take over and bypass those checks.
            if e.prefab=="beefalo" then return end
            if guard_hounds[e.prefab] and e.prefab~="hound" then return end
            if e.prefab=="hound" and not G.TheWorld.state.isnight then
                -- Personal defence already checked our attacker. Do not undo a
                -- successful diversion by selecting the same dog as an escort.
                local victim=c.combat.target
                if not victim or victim==a or (victim~=r.player and
                    victim._jev_companion_owner~=a._jev_companion_owner) then return false end
            end
            if e.prefab=="frog" then
                -- A second frog joining the same fight must not cancel the active swing.
                local q=r.active
                if q and q.op=="attack" and q.attack_target and q.attack_target.prefab=="frog" then return end
                if E.health_ratio(a)<.5 or Perception.frog_rain(G) then return end
                -- A close frog actively targeting this hunter is a personal
                -- counterattack. Never use it to unlock a teammate rescue.
                if counter_frog(e) then return true end
                if r.frog_equip then return end
            end
            if e.prefab=="tallbird" and (now<(r.bird_avoid_until or 0) or not Duel.safe(G,E,a,e,true)) then return end
            local t=c.combat.target
            -- A clockwork pursuing the hunter herself should go through evasion.
            if t==a and (e.prefab=="knight" or e.prefab=="rook" or e.prefab=="bishop") then return end
            if not guard_hounds[e.prefab] and not (t and (t==a or t==r.player or
                t._jev_companion_owner==a._jev_companion_owner)) then return end
            if ready==nil then ready=not not guard_ready(a) end
            return ready
        end
        if eligible(r.guard_enemy,18) and guard_hounds[r.guard_enemy.prefab] then return r.guard_enemy end
        -- Keep the same attacker until it disengages. If it drops out
        -- between scans, check the next attacker before starting evasion.
        local on_frog=r.guard_enemy and r.guard_enemy.prefab=="frog"
        if on_frog and eligible(r.guard_enemy,18) then return r.guard_enemy end
        if not on_frog and now<(r.guard_scan or 0) and not (r.active and r.active.op=="equip") then
            if eligible(r.guard_enemy,18) then return r.guard_enemy end
            return
        end
        r.guard_scan=now+.25
        local x,z=E.position(a)
        local best,score
        for _,e in ipairs(G.TheSim:FindEntities(x,0,z,16,{"_combat"},{"INLIMBO","player","playerghost"})) do
            if eligible(e,16) then
                local cost=E.distance(a,e)+(guard_hounds[e.prefab] and 0 or 20)
                if not score or cost<score then best,score=e,cost end
            end
        end
        return best
    end
    -- Guard combat runs outside the task board. Never rely on a later
    -- planner tick to replace a work tool or keep a light alive.
    local guard_rank={spear_wathgrithr_lightning_charged=68,spear_wathgrithr_lightning=59.5,
        wathgrithr_shield=51,spear_wathgrithr=50,spear=34,axe=27.2,pickaxe=27.2,
        goldenaxe=27.2,goldenpickaxe=27.2,shovel=17}
    guard_score=function(item)
        if not item or not item:IsValid() or not item.components.equippable then return 0 end
        local uses=item.components.finiteuses
        if uses and uses.GetUses and uses:GetUses()<=0 then return 0 end
        if item.prefab=="hambat" then
            local weapon=item.components.weapon
            if weapon and type(weapon.damage)=="number" then return weapon.damage end
            if Duel.fresh_bat(item) then return 60 end
        end
        return guard_rank[item.prefab] or 0
    end
    arm_guard=function(a,r,now)
        local inv=a.components.inventory
        if not inv then return true end
        local hand=inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)
        local state=G.TheWorld.state
        if state.isnight and not state.isfullmoon then
            -- LightWatcher also sees the torch itself. Only stow near a
            -- separate fire. Retreat to a close fire instead of chasing out.
            local fire=find_lit_fire(a,8)
            if not fire or fire.dist>2.5 then
                if E.darkness_reflex(a,now,r) then return false end
                if fire then E.move(a,fire.x,fire.z);return false end
                return true
            end
        end
        local best,score=hand,guard_score(hand)
        for _,item in ipairs(inv:FindItems(function(i) return guard_rank[i.prefab] or i.prefab=="hambat" end)) do
            local value=guard_score(item)
            if value>score then best,score=item,value end
        end
        if best~=hand then
            inv:Equip(best)
            local ok=inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)==best
            if trace then trace("guard_weapon",{buddy_guid=a.GUID,prefab=best.prefab,equipped=ok}) end
            if not ok then return false end
        end
        return true
    end
    function E.guard_fight(r,target,now)
        local a=r.buddy
        local c=a.components
        if r.guard_enemy~=target then
            Duel.clear(a)
            r.guard_enemy=target
            r.guard_swing=nil
            if trace then trace("guard_intercept",{buddy_guid=a.GUID,target_guid=target.GUID,prefab=target.prefab}) end
        end
        local step=guard_hounds[target.prefab] and r.dog_step
            or personal_shadow(target) and r.shadow_window and r.shadow_window.step
        if step then
            if not step.sent then
                step.sent=true
                a:ClearBufferedAction()
                E.move(a,step.x,step.z)
                r.guard_swing=nil
            end
            return
        end
        if r.hold_dog==target then
            if not (r.dog_wait and r.dog_wait.guid==target.GUID) and (a.prefab=="wickerbottom"
                or ((r.is_self or a==r.player) and a.prefab=="wathgrithr")) then arm_guard(a,r,now) end
            E.stop(a)
            return
        end
        local single=target.prefab=="tallbird"
        if not single and ((a.sg and (a.sg:HasStateTag("attack") or a.sg:HasStateTag("busy")))
            or now<(r.guard_swing or 0)) then return end
        r.guard_swing=now+.3
        local inv=c.inventory
        if inv then
            local function wear(name,slot)
                local held=inv:GetEquippedItem(slot)
                if held and held.prefab==name then return end
                local item=inv:FindItem(function(i) return i.prefab==name and i.components.equippable~=nil end)
                if item then inv:Equip(item) end
            end
            if personal_shadow(target) or a.prefab=="wathgrithr" or guard_hounds[target.prefab] and target.components.combat
                and target.components.combat.target==a then
                local hat=best_guard_helmet(inv)
                if hat and inv:GetEquippedItem(G.EQUIPSLOTS.HEAD)~=hat then inv:Equip(hat) end
            elseif a.prefab~="wickerbottom" then
                wear("wathgrithrhat",G.EQUIPSLOTS.HEAD)
            end
            if not single then
                if not arm_guard(a,r,now) then return end
            else
                local hand=inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)
                if not (G.TheWorld.state.isnight and hand and (hand.prefab=="torch" or hand.prefab=="lantern"))
                    and not Duel.fresh_bat(hand) then
                    local bat=a.prefab=="wathgrithr" and inv:FindItem(Duel.fresh_bat)
                    if bat then inv:Equip(bat) else wear("spear_wathgrithr",G.EQUIPSLOTS.HANDS) end
                end
            end
        end
        if single then
            if not E.single_bird(a,target,now) then
                r.bird_avoid_until=now+4
                Duel.clear(a);E.stop(a)
            end
            return
        end
        if c.combat.target~=target then c.combat:SetTarget(target) end
        local queued=a:GetBufferedAction()
        if queued and queued.action==G.ACTIONS.ATTACK and queued.target==target then return end
        if not c.combat:InCooldown() then
            local strike=G.BufferedAction(a,target,G.ACTIONS.ATTACK)
            if personal_shadow(target) then
                local tx,tz=E.position(target)
                strike.validfn=function()
                    if r.guard_enemy~=target or not target:IsValid() or not target.components.combat
                        or target.components.combat.target~=a or not c.combat:CanTarget(target) then return false end
                    local x,z=E.position(target)
                    return (tx-x)^2+(tz-z)^2<=1 and shadow_contact(r,a,target,G.GetTime and G.GetTime() or now)
                end
            end
            c.locomotor:PushAction(strike,true)
        end
    end

    -- Fire contact and overheating are independent native health signals.
    -- Only scan when the actor is actually exposed. A lit cooking fire alone
    -- must not interrupt cooking, refuelling or nighttime illumination.
    function E.fire_threat(a)
        local health=a.components and a.components.health
        if not health or not health.takingfiredamage then return end
        local x,z=E.position(a)
        local nearest,dist
        for _,e in ipairs(G.TheSim:FindEntities(x,0,z,5,nil,{"INLIMBO","FX","DECOR"})) do
            local b=e.components and e.components.burnable
            if e~=a and e:IsValid() and not FIRE_SOURCES[e.prefab] and b and b:IsBurning() then
                local ex,ez=E.position(e)
                local d=(ex-x)^2+(ez-z)^2
                if d<=25 and (not dist or d<dist) then
                    dist=d
                    nearest={guid=e.GUID,prefab=e.prefab,x=ex,z=ez,radius=4,kind="fire"}
                end
            end
        end
        return nearest
    end
    -- A directed approach to the near edge of the web can draw out a spider.
    -- Do not suppress actual attackers, incidental travel, or retreat after arrival.
    local function web_probe(a,r,x,z,ex,ez)
        local leg=r and r.active
        if not leg or leg.op~="move" or r.escape or not G.TheWorld.state or not G.TheWorld.state.isday
            or type(leg.x)~="number" or type(leg.z)~="number" then return false end
        local dx,dz=leg.x-ex,leg.z-ez
        local d2=dx*dx+dz*dz
        if d2<1 or d2>25 or (x-ex)*dx+(z-ez)*dz<d2 then return false end
        local inv=a.components.inventory
        return inv and inv.GetEquippedItem and guard_score(inv:GetEquippedItem(G.EQUIPSLOTS.HANDS))>=27
    end
    function E.threats(a,r,for_evasion,entities)
        local x,z=E.position(a)
        local threats={}
        entities=entities or G.TheSim:FindEntities(x,0,z,THREAT_RADIUS,{"_combat"},{"INLIMBO","player","playerghost"})
        local frog_alert=perception.frog_alert(a,entities)
        for _,e in ipairs(entities) do
            local c=e.components or {}
            if e~=a and e:IsValid() and not NON_THREAT_ALLY[e.prefab] and c.combat
                and not (c.health and c.health:IsDead())
                and not (c.follower and c.follower.leader and c.follower.leader:HasTag("player")) then
                local ex,ez=E.position(e)
                local dist2=(ex-x)^2+(ez-z)^2
                local targeting_me=c.combat.target==a
                local bishop_radius=perception.bishop_radius(e.prefab)
                local bee_radius=perception.bee_radius(a,e)
                local retreat_margin=r and r.escape and 4 or 0
                local close_hostile=(bishop_radius and dist2<=(bishop_radius+retreat_margin)^2) or
                    (boss(e) and dist2<=16*16) or
                    (bee_radius and dist2<=(bee_radius-(r and r.escape and 0 or 2))^2) or
                    ((e:HasTag("hostile") or e:HasTag("monster")) and dist2<=6*6 and not E.passive_shadow(a,e))
                -- A pacified treeguard retains its epic tag. Its tag alone is
                -- not an attack. Keep normal route clearance and real aggro.
                if (e.prefab=="leif" or e.prefab=="leif_sparse") and not targeting_me then
                    close_hostile=false
                end
                if e.prefab=="frog" then close_hostile=frog_alert and dist2<=6*6 end
                if close_hostile and e.prefab=="spiderden" and not targeting_me and not boss(e)
                    and web_probe(a,r,x,z,ex,ez) then
                    r.active.web_probe=true
                    close_hostile=false
                end
                -- A slow personal nightmare can pursue across the full 24-unit scan.
                -- Keep it visible to planning. Recheck proximity on every evade scan
                -- so a distant lock alone cannot hold the actor in perpetual flight.
                local distant_crawler=for_evasion and e.prefab=="crawlinghorror"
                    and dist2>(8+retreat_margin)^2
                if close_hostile or (targeting_me and not distant_crawler) then
                    threats[#threats+1]={guid=e.GUID,prefab=e.prefab,x=ex,z=ez,radius=bishop_radius or bee_radius or 8,kind="hostile",targeting_buddy=targeting_me}
                end
            end
        end
        -- Stay near a healthy sister against a single prey species, even
        -- in groups (or a lone tallbird while Abigail holds aggro). Pull back if Wendy is exposed or other hostiles join.
        if managed_wendy(r,a) and #threats>=1 then
            local bond=a.components.ghostlybond
            local pet=bond and bond.summoned and bond.ghost
            if can_hunt(a,pet) then
                if quarry[threats[1].prefab] then
                    for _,h in ipairs(threats) do
                        if h.prefab~=threats[1].prefab or h.targeting_buddy
                            or (h.x-x)^2+(h.z-z)^2<9 then return threats end
                    end
                    return {}
                elseif #threats==1 and threats[1].prefab=="tallbird" and not threats[1].targeting_buddy then
                    return {}
                end
            end
        end
        return threats
    end
    -- A temporary break in targeting isn't a new fight. This state is local to
    -- one actor and never survives a world reload.
    function E.track_tree(r,threats,escape,now)
        local a=r.buddy
        for _,h in ipairs(threats) do
            if (h.prefab=="leif" or h.prefab=="leif_sparse") and h.targeting_buddy and h.guid then
                local t=a._jev_tree_chase
                if not t or t.guid~=h.guid or now-t.seen>15 then
                    t={guid=h.guid,started=now,hits=0,restarts=0,blocked={},stalls=0}
                    a._jev_tree_chase=t
                    if trace then trace("tree_chase",{buddy_guid=a.GUID,guid=h.guid,time=now}) end
                end
                if escape.tree~=t then
                    escape.tree=t
                    t.restarts=t.restarts+1
                end
                t.seen,t.x,t.z=now,h.x,h.z
                local x,z=E.position(a)
                if t.goal and now-t.since>=1.5 then
                    if (x-t.ax)^2+(z-t.az)^2<.5^2 and (x-t.goal.x)^2+(z-t.goal.z)^2>1 then
                        table.insert(t.blocked,{x=t.goal.x,z=t.goal.z,until_time=now+6})
                        t.stalls=t.stalls+1
                        if #t.blocked>4 then table.remove(t.blocked,1) end
                        escape.destination=nil
                    end
                    t.goal=nil
                end
                if not t.goal then t.ax,t.az,t.since=x,z,now end
                -- Do not touch a spectator, an expired lease, a light or a different helmet.
                if r.host_return and not r.lease_expired and r.is_self and a==r.player and E.is_host_manager(a)
                        and (h.x-x)^2+(h.z-z)^2<=100 and now>=(t.check or 0) then
                    t.check=now+1
                    local inv=a.components.inventory
                    local head=inv and inv:GetEquippedItem(G.EQUIPSLOTS.HEAD)
                    if inv and (not head or head.prefab=="footballhat" or head.prefab=="beefalohat")
                            and not (a.sg and a.sg:HasStateTag("busy")) then
                        local best,percent=nil,0
                        for _,i in ipairs(inv:FindItems(function(v) return v.prefab=="footballhat"
                                and v:IsValid() and v.components.armor~=nil end)) do
                            local p=i.components.armor:GetPercent()
                            if p>percent then best,percent=i,p end
                        end
                        local armor=head and head.components.armor
                        local left=armor and armor:GetPercent() or 0
                        if best and left<=.30 and percent>left then inv:Equip(best) end
                    end
                end
                return
            end
        end
        escape.tree=nil
    end
    -- A local search point may be behind us after just a few seconds of
    -- flight. Keep the known camp bearing only on a leg already heading home.
    function E.shadow_route(r,now)
        local a,q=r.buddy,r.active
        local route=r.shadow_route
        if route and (route.expires<=now or route.actor~=a or route.revision~=r.revision) then
            r.shadow_route=nil;route=nil
        end
        if not q then return route and route.goal end
        local memory=a._jev_companion_places
        local goal
        if (q.op=="move" or q.op=="search") and type(q.x)=="number" and type(q.z)=="number" then
            goal={x=q.x,z=q.z}
            local home=memory and memory.home
            if home and type(home.x)=="number" and type(home.z)=="number" then
                local x,z=E.position(a)
                local before=(home.x-x)^2+(home.z-z)^2
                if before>12^2 and (home.x-q.x)^2+(home.z-q.z)^2<before then
                    goal={x=home.x,z=home.z}
                end
            end
        elseif q.op=="visit_building" and q.args and memory and memory.rows then
            local p=memory.rows[q.args.building_id]
            if p and type(p.x)=="number" and type(p.z)=="number" then goal={x=p.x,z=p.z} end
        end
        r.shadow_route=goal and {actor=a,revision=r.revision,goal=goal,expires=now+12} or nil
        return goal
    end
    function E.escape_point(a,threats,escape)
        local x,z=E.position(a)
        return perception.escape_point(a,threats,G.TheSim:FindEntities(x,0,z,20,nil,{"INLIMBO","FX","DECOR"}),escape)
    end
    -- Finish one nearby ground pickup on the way out. The vanilla pair of
    -- strikes lands at frames 7 and 17; cooldown starts before either hit.
    function E.tentacle_pickup(a,q,threats,now)
        if #threats~=1 or threats[1].prefab~="tentacle" or not q or q.op~="collect"
            or not q.args or q.args.follow_guids or q.current_guid or q.berry or q.nursery_receipt
            or not q.started or not q.product or not q.before
            or not a.components.health or E.health_ratio(a)<.65
            or (a.components.health.currenthealth or 0)<75 or a.components.health.takingfiredamage
            or not a.components.hunger or a.components.hunger.current<=0
            or G.TheWorld.state.isnight then return false end
        local h=threats[1]
        local e=G.Ents[h.guid]
        if not e or not e:IsValid() or not e.sg or not e.sg.HasStateTag
            or e.sg:HasStateTag("attack") or not e.components.combat then return false end
        local t=E.collect_target(a,q.args.target_guid)
        if not t or not t.can_take or t.set_aside or t.kind~="pickup" or t.product~=q.product
            or t.distance>2 or not E.clear_collect_path(a,t) then return false end
        local x,z=E.position(a)
        local range=(G.TUNING or {}).TENTACLE_ATTACK_DIST or 4
        local outer=range+.75
        local here=(x-h.x)^2+(z-h.z)^2
        local there=(t.x-h.x)^2+(t.z-h.z)^2
        -- Outside melee allow a short approach along the edge. Inside,
        -- finish only an item already at our feet after BOTH swings.
        local limit=.75
        if here<outer^2 or there<outer^2 or h.targeting_buddy then
            local c=e.components.combat
            if not c.GetCooldown or c:GetCooldown()<1.1 or e.sg:HasStateTag("busy")
                or t.distance>1 or here<(range-.4)^2 or there<here-.01 then return false end
            limit=.35
        end
        if q.tentacle_guid and q.tentacle_guid~=h.guid then return false end
        q.tentacle_guid=h.guid
        q.tentacle_until=math.min(q.tentacle_until or now+limit, now+limit)
        if now>=q.tentacle_until or now-q.started>=8 then return false end
        local exit=E.escape_point(a,threats,{})
        return exit~=nil and (exit.x-x)*(x-h.x)+(exit.z-z)*(z-h.z)>0
    end
    function E.search_found(a,products,claimed)
        local wanted={};for _,name in ipairs(products) do wanted[name]=true end
        local x,z=E.position(a)
        local tools
        for _,e in ipairs(G.TheSim:FindEntities(x,0,z,E.resource_radius,nil,{"INLIMBO","FX","DECOR"})) do
            if not (claimed and claimed[e.GUID]) then
                local row=target(a,e)
                if row and not row.set_aside and wanted[row.product] then return true end
                local work=native.work_target(a,e.GUID)
                if work then
                    for _,name in ipairs(work.products) do
                        if wanted[name] then
                            tools=tools or native.work_tools(a)
                            if tools[work.work] then return true end
                            break
                        end
                    end
                end
            end
        end
        if wanted.charcoal and E.count(a,"torch")>0 and native.camp_work then
            local camp=native.camp_work(a)
            for _,tree in ipairs(camp and camp.trees or {}) do
                if tree.status=="ignitable" or tree.status=="burnt" then return true end
            end
        end
        return false
    end
    function E.say(a,text,r)
        if not a.components.talker then return end
        local token,revision=r.token,r.revision;local lines,chars={},{}
        a._jev_companion_speech_serial=(a._jev_companion_speech_serial or 0)+1
        local serial=a._jev_companion_speech_serial
        for c in text:gmatch("[%z\1-\127\194-\244][\128-\191]*") do
            chars[#chars+1]=c;if #chars==60 then lines[#lines+1]={text=table.concat(chars),count=#chars};chars={} end
        end
        if #chars>0 then lines[#lines+1]={text=table.concat(chars),count=#chars} end
        local delay=0
        for _,line in ipairs(lines) do
            local duration=math.min(8,math.max(3,1.5+line.count*.09))
            local message=line.text
            a:DoTaskInTime(delay,function()
                if a:IsValid() and r.token==token and r.revision==revision and a._jev_companion_speech_serial==serial
                    and not E.dead(a) then
                    -- No talking animation: feedback must not interrupt walking or working.
                    -- Keep native networking enabled so nearby clients see the same overhead bubble.
                    a.components.talker:Say(message,duration,true,true,false)
                end
            end)
            delay=delay+duration+.15
        end
    end
    function E.home_portal(player,a,r,entities,hosted,is_self)
        -- The managed host uses host_return, never portal_auto. A shared
        -- waypoint alone cannot confirm arrival or establish the home.
        if is_self or not (r.portal_auto or (hosted and r.host_return))
                or a._jev_companion_owner~=player.userid then return end
        for _,e in ipairs(entities) do
            if (e.prefab=="multiplayer_portal" or e.prefab=="multiplayer_portal_moonrock")
                    and e:IsValid() and E.distance(a,e)<=16 then
                local px,pz=E.position(e)
                return {guid=e.GUID,prefab=e.prefab,x=round(px),z=round(pz)}
            end
        end
    end
    function E.snapshot(player,a,r)
        local px,pz=E.position(player)
        local hosted=a and a==player and a._jev_companion_slot and a._jev_companion_slot.host_manager==true
            and E.is_host_manager(player) or false
        local is_self=not hosted and (r.is_self==true or (a~=nil and a==player))
        local base_caps=is_self and {"stay","move","collect","stop","say"} or {"follow","stay","move","collect","stop","say"}
        local state={owner={guid=player.GUID,userid=player.userid,position={x=round(px),z=round(pz)}},bound=a~=nil,revision=r.revision or 0,
            token=r.token,mode=r.mode or "stay",is_self=is_self,host_manager=hosted,sampled_at=G.GetTime(),capabilities=base_caps,
            simulation={scan_radius=E.scan_radius,action_delay_ms=E.action_delay_ms}}
        if not a or not a:IsValid() then state.bound=false;return state end
        local x,z=E.position(a);local c=a.components;local items,counts=inventory(a);local nearby={}
        local entities=G.TheSim:FindEntities(x,0,z,E.scan_radius or 20,nil,{"INLIMBO","FX","DECOR"})
        -- A successful native placement gives us the exact fire even if
        -- the generic scan omits it. Never resurrect a despawned entity.
        if a._jev_cooking_fire then
            local pit=G.Ents[a._jev_cooking_fire]
            if not pit or not pit:IsValid() then a._jev_cooking_fire=nil
            elseif E.distance(a,pit)<=20 and not pit:HasTag("INLIMBO") then
                local found=false
                for _,v in ipairs(entities) do if v==pit then found=true;break end end
                if not found then entities[#entities+1]=pit end
            end
        end
        local resting={}
        for _,e in ipairs(entities) do
            local row=target(a,e)
            if row and row.set_aside then resting[#resting+1]=row
            elseif row then nearby[#nearby+1]=row end
        end
        if #resting>0 then state.set_aside=resting end
        table.sort(nearby,function(l,r) return l.distance<r.distance end)
        local selected,seen,rest={},{},{}
        for _,row in ipairs(nearby) do
            if not seen[row.product] then selected[#selected+1]=row;seen[row.product]=true else rest[#rest+1]=row end
        end
        for _,row in ipairs(rest) do if #selected>=48 then break end;selected[#selected+1]=row end
        while #selected>48 do table.remove(selected) end
        local temp=c.temperature and c.temperature.GetCurrent and round(c.temperature:GetCurrent()) or nil
        if not is_self and not E.dead(a) and ((temp and temp<20) or a._jev_cooking_fire
                or (c.hunger and c.hunger.max and c.hunger.current<.85*c.hunger.max)) then
            native.fire_scan(a,entities,math.min(E.scan_radius or 20,15))
        end
        state.buddy={guid=a.GUID,prefab=a.prefab,position={x=round(x),z=round(z)},inventory=counts,items=items,
            taking_fire_damage=c.health.takingfiredamage==true,
            on_web=c.locomotor and c.locomotor.wasoncreep==true,
            owner_distance=round(E.distance(a,player)),health=c.health.currenthealth,health_max=c.health.maxhealth,dead=E.dead(a),
            health_cap=c.health.GetMaxWithPenalty and c.health:GetMaxWithPenalty() or nil,
            hunger=c.hunger and c.hunger.current,hunger_max=c.hunger and c.hunger.max,
            sanity=c.sanity and c.sanity.current,sanity_max=c.sanity and c.sanity.max,
            moisture=c.moisture and c.moisture.GetMoisture and round(c.moisture:GetMoisture()) or nil,
            moisture_max=c.moisture and c.moisture.GetMaxMoisture and round(c.moisture:GetMaxMoisture()) or nil,
            freezing=temp~=nil and temp<=5 or false,overheating=temp~=nil and temp>=65 or false,
            temperature=temp}
        if a.LightWatcher and a.LightWatcher.IsInLight then
            state.buddy.in_light = a.LightWatcher:IsInLight() == true
        end
        if (hosted or not is_self) and c.inventory.itemslots and c.inventory.maxslots then
            local free=0
            for i=1,c.inventory.maxslots do
                if not c.inventory.itemslots[i] then free=free+1 end
            end
            state.buddy.free_slots=free
            local pack=c.inventory.GetOverflowContainer and c.inventory:GetOverflowContainer()
            if pack and pack.slots and pack.numslots then
                local empty=0
                for i=1,pack.numslots do if not pack.slots[i] then empty=empty+1 end end
                state.buddy.pack_free_slots=empty
            end
        end
        if state.buddy.dead then
            -- Keep the ghost's observation sparse. Only the client's reconnect
            -- check needs its world identity, not the live action planner.
            state.ghost_world_id=session_id(G)
            state.buddy.health=0
            state.buddy.hunger=nil
            state.buddy.hunger_max=nil
            state.buddy.sanity=nil
            state.capabilities={}
            return state
        end
        state.foods=native.foods(a)
        if a.prefab=="wickerbottom" then state.library=nextgen.library(a) end
        if a.prefab=="wathgrithr" and nextgen.wathgrithr_stage then state.wathgrithr_stage=nextgen.wathgrithr_stage(a) end
        -- Read-only: never modify the account or use a different character's tree.
        local tree=a.components.skilltreeupdater
        if tree and tree.GetActivatedSkills then
            local ok,skills=pcall(tree.GetActivatedSkills,tree)
            -- Headless actors can expose activated skills without an account point balance.
            local known,points=false,nil
            if tree.GetAvailableSkillPoints then known,points=pcall(tree.GetAvailableSkillPoints,tree) end
            if ok and (type(skills)=="table" or (skills==nil and known and type(points)=="number")) then
                local active={}
                for id,on in pairs(skills or {}) do
                    if type(id)=="string" and on then active[#active+1]=id end
                end
                table.sort(active)
                state.character_skills={prefab=a.prefab,active=active}
                if known and type(points)=="number" then state.character_skills.available=points end
            end
        end
        if native.can_roast_acorn then state.can_roast_acorn=native.can_roast_acorn(a) end
        state.can_roast_produce=true
        if state.foods then
            state.capabilities[#state.capabilities+1]="eat"
            if c.hunger and c.hunger.max and c.hunger.max>0 then state.capabilities[#state.capabilities+1]="hunger" end
        end
        state.healers=native.healers(a)
        if c.health and c.health.maxhealth and c.health.maxhealth>0 then state.capabilities[#state.capabilities+1]="heal" end
        if c.temperature then
            state.capabilities[#state.capabilities+1]="thermal"
            state.thermal=native.thermal(a)
        end
        state.nearby=selected;state.resources_complete=#nearby<=48
        state.escape=r.escape and {status=r.escape.status,threat_prefab=r.escape.threat_prefab} or nil
        state.action=r.active and {id=r.active.id,op=r.active.op,status="running",
            work=r.active.op=="work" and r.active.args.work or nil} or nil
        state.perception=perception.observe(a,entities,player)
        if state.perception and not is_self and G.ACTIONS and G.ACTIONS.JUMPIN and a.sg and c.locomotor then
            E.wormhole.enrich(state.perception)
            state.capabilities[#state.capabilities+1]="jump_wormhole"
        end
        if state.perception then state.capabilities[#state.capabilities+1]="search" end
        state.map_tracking=a._jev_companion_mapicon~=nil and a._jev_companion_mapicon:IsValid() or false
        state.map_sharing=state.map_tracking and a._jev_companion_mapicon.components.maprevealer~=nil
            and a._jev_companion_mapicon.components.maprevealer:GetPrivateOwner()==player or false
        state.map_error=r.map_error
        state.motion=E.motion(a)
        state.follow_state=r.follow_state
        for name,value in pairs(native.snapshot(a,entities)) do state[name]=value end
        local portal=E.home_portal(player,a,r,entities,hosted,is_self)
        state.places=places.snapshot(a,state.structures,portal)
        if not is_self then state.hound_field=E.hound_field(r) end
        if not is_self and native.farm_scan then
            state.farm=native.farm_scan(a,entities)
            if state.farm then state.capabilities[#state.capabilities+1]="farm_plot"
            elseif native.shared_storage then state.farm=native.shared_storage(a,entities) end
        end
        if not is_self and native.fishing_scan then
            state.fishing=native.fishing_scan(a,entities)
            state.capabilities[#state.capabilities+1]="pond_fish"
        end
        state.refueling=native.refueling(a,entities)
        state.camp_work=native.camp_work(a,entities)
        if state.camp_work and not is_self then
            state.charcoal_progress=CampMemory.report(a,state.camp_work,nearby,counts.charcoal or 0,E.now(),x,z)
            state.camp_work.rabbit_traps=nextgen.rabbit_traps(a,entities)
            if (counts.rabbit or 0)>0 then state.camp_work.rabbit_meal=nextgen.rabbit_meal(a) end
        end
        if state.camp_work and (counts.trap or 0)>0 then
            state.camp_work.rabbit_holes=nextgen.rabbit_holes(a,entities)
        end
        if hosted then
            state.beefalo_hunt=native.bell_scan(a,entities)
            if state.beefalo_hunt then state.capabilities[#state.capabilities+1]="beefalo_bell" end
        end
        state.enemies=native.enemies(a,player,entities)
        local hit=a._jev_last_hit
        if hit and E.now()-hit.time<30 then
            state.recent_hit={}
            for k,v in pairs(hit) do state.recent_hit[k]=v end
            state.recent_hit.age=E.now()-hit.time
        end
        local t=a._jev_tree_chase
        if t and E.now()-t.seen<30 then
            local lock="out_of_view"
            local e=G.Ents[t.guid]
            if e and e:IsValid() and e.components.combat and E.distance(a,e)<=20 then
                lock=e.components.combat.target==a and "targeting" or "not_targeting"
            end
            local head=a.components.inventory:GetEquippedItem(G.EQUIPSLOTS.HEAD)
            local armor=head and head.components.armor
            local raw=hit and hit.attacker_guid==t.guid and hit.time>=t.started and hit.raw_damage
            state.tree_chase={guid=t.guid,x=t.x,z=t.z,lock=lock,last_seen_s=E.now()-t.seen,
                interruptions=t.restarts,hits=t.hits,stalls=t.stalls,exit=t.goal,
                similar_hits=armor and head.prefab=="footballhat" and armor.condition and raw and raw>0
                    and math.floor(armor.condition/(raw*.8)) or nil}
        end
        state.guarding=r.guard_enemy~=nil
        if a.prefab=="wendy" then
            E.sister_status(a,state)
            if not is_self and native.sister_scan then
                state.sister_commands=native.sister_scan(a,state.enemies)
                state.capabilities[#state.capabilities+1]="abigail_command"
            end
        end
        state.capabilities[#state.capabilities+1]="visit_building"
        state.capabilities[#state.capabilities+1]="home"
        state.capabilities[#state.capabilities+1]="refuel"
        state.capabilities[#state.capabilities+1]="cook_meal"
        state.capabilities[#state.capabilities+1]="ignite_tree"
        state.capabilities[#state.capabilities+1]="deploy"
        state.capabilities[#state.capabilities+1]="fertilize"
        state.capabilities[#state.capabilities+1]="dry_meat"
        if c.combat then state.capabilities[#state.capabilities+1]="combat" end
        for name,value in pairs(storage.snapshot(a,entities,r)) do state[name]=value end
        local bag=state.buddy.inventory or {}
        if ((a.prefab=="wendy" or a.prefab=="wickerbottom") and not is_self) or (hosted and state.farm and state.farm.solo_storage) or bag.dug_grass or bag.dug_sapling
                or bag.dug_berrybush or bag.dug_berrybush2 or bag.dug_berrybush_juicy then
            -- A non-host can bring the first batch before the first public chest.
            state.farm=state.farm or {}
            state.farm.nursery=Nursery.scan(G,E,a,state,entities)
        end
        for _,name in ipairs((hosted or is_self) and {"storage","give_buddy","drop_item"} or {"storage","give_owner","give_buddy","drop_item"}) do state.capabilities[#state.capabilities+1]=name end
        if not is_self and c.trader then state.capabilities[#state.capabilities+1]="receive_item" end
        state.capabilities[#state.capabilities+1]="equip";state.capabilities[#state.capabilities+1]="unequip";state.capabilities[#state.capabilities+1]="work"
        if c.builder then for _,name in ipairs({"recipes","craft","place"}) do state.capabilities[#state.capabilities+1]=name end end
        local is_insomniac=a.prefab=="wickerbottom" or (a.HasTag and a:HasTag("insomniac"))
        for _,name in ipairs(Nextgen.CAPABILITIES) do
            if (name~="sleep_in_tent" or not is_insomniac) and (name~="prepare_rabbit" or not is_self) then
                state.capabilities[#state.capabilities+1]=name
            end
        end
        state.world=world_time(G)
        local loco=c.locomotor
        if state.world.phase_duration_seconds and loco and loco.GetRunSpeed then
            local speed=loco:GetRunSpeed()
            if speed>0 then
                state.buddy.run_speed=round(speed)
                if not is_self then state.capabilities[#state.capabilities+1]="timed_return" end
            end
        end
        return state
    end
    return E
end
return M
