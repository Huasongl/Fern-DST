local json = require("json")
local encode = json.encode_compliant or json.encode
local LAB = {}
rawset(_G, "LAB", LAB)
local actor, client, server, duo_mode
local death
local web_entries = {}
local function emit(tag, obj)
    print("[HEADLESS]" .. tag .. " " .. encode(obj))
end

function LAB.status()
    if death then
        emit("STATUS",death)
        return
    end
    local x, _, z = actor.Transform:GetWorldPosition()
    local state = TheWorld.state
    local counts = {}
    local function collect(item)
        counts[item.prefab] = (counts[item.prefab] or 0) + (item.components.stackable and item.components.stackable:StackSize() or 1)
    end
    local inv = actor.components.inventory
    for _,item in pairs(inv.itemslots) do collect(item) end
    for _,item in pairs(inv.equipslots) do collect(item) end
    emit("STATUS", {day=state.cycles+1, phase=state.phase, time=state.time,
        inventory=counts, web_entries=web_entries[state.cycles+1] or 0,
        players=#AllPlayers, character=actor.prefab, dead=actor:HasTag("playerghost") or actor.components.health:IsDead(),
        x=x, z=z, world_id=TheNet:GetSessionIdentifier(), hunger=actor.components.hunger.current,
        health=actor.components.health.currenthealth, invincible=actor.components.health:IsInvincible()})
end

function LAB.scale(n)
    TheSim:SetTimeScale(n)
    emit("SCALE", {scale=n})
end

function LAB.command(cmd)
    client:command(cmd)
end

local pending, seq = {}, 0
local function rpc(payload, callback)
    seq = seq+1
    pending[seq] = callback
    local raw = encode({req_id=seq,session_gen=1,payload=payload})
    local count = math.ceil(#raw/1800)
    for i=1,count do
        print("[HEADLESS]CHUNK "..seq.." HTTP_REQ "..i.."/"..count.." "..raw:sub(1800*(i-1)+1,1800*i))
    end
end

-- Reply callback expected by the upstream console transport.
local partial
function LAB.reply_part(id, index, final, piece)
    if not pending[id] then return end
    if index == 1 then partial = {id=id, parts={}} end
    if not partial or partial.id ~= id or index ~= #partial.parts + 1 then return end
    partial.parts[index] = piece
    if final then
        local raw = table.concat(partial.parts)
        partial = nil
        HEADLESS.http_reply(id, raw)
    end
end

rawset(_G, "HEADLESS", {http_reply=function(id, raw)
    local cb = pending[id]
    pending[id] = nil
    if cb then cb(raw and json.decode(raw) or nil) end
end})

-- DST may visit separate callbacks on the same tick in arbitrary order.
-- Preserve submission order without bypassing the server's sequence checks.
function LAB.deferred_channel(deliver)
    local pending={}
    return function(packet)
        pending[#pending+1]=encode(packet)
        if #pending>1 then return end
        TheWorld:DoTaskInTime(0,function()
            local batch=pending
            pending={}
            for _,raw in ipairs(batch) do deliver(json.decode(raw)) end
        end)
    end
end

function LAB.pair()
    assert(duo_mode)
    client:summon("小克 wickerbottom",true,"buddy2")
    client:summon("肥鱼 wendy",false,"buddy1")
    if duo_mode=="trio" then client:summon("小妮 wathgrithr",false,"buddy4") end
end

-- A native actor without a network client does not keep the surrounding
-- entities awake. Otherwise the bird spawner removes its birds next tick,
-- before their normal landing, foraging and takeoff can run.
function LAB.track_local_birds(spawner, players)
    if not spawner or not spawner.SpawnBird or spawner._lab_local_birds then return end
    local spawn = spawner.SpawnBird
    local function near_player(bird)
        for _, player in ipairs(players) do
            if player:IsValid() and not player:HasTag("playerghost")
                and bird:GetDistanceSqToInst(player) <= 32 * 32 then
                return true
            end
        end
        return false
    end
    spawner._lab_local_birds = true
    function spawner:SpawnBird(...)
        local bird = spawn(self, ...)
        if bird and bird:IsValid() and bird:HasTag("bird") and near_player(bird) then
            bird.entity:SetCanSleep(false)
            local check
            check = bird:DoPeriodicTask(1, function(inst)
                if inst:IsInLimbo() or not near_player(inst)
                    or (inst.components.health and inst.components.health:IsDead()) then
                    check:Cancel()
                    inst.entity:SetCanSleep(true)
                end
            end)
        end
        return bird
    end
end

-- The offline lab loads the companion scripts directly, without modmain.
-- Bind the same server-side shovel stroke to the already loaded Wilson graph.
function LAB.install_level_action(G, player)
    local graph = player.sg.sg
    assert(G.TheWorld.ismastersim and graph.name == "wilson")
    if G.ACTIONS.JEV_LEVEL_MOUND then
        assert(graph.actionhandlers[G.ACTIONS.JEV_LEVEL_MOUND], "Unbound mound action")
        return
    end
    require("jev_farm_grid").install(G, function(id, label, fn)
        assert(id == "JEV_LEVEL_MOUND")
        local action = G.Action()
        action.id, action.str, action.fn = id, label, fn
        G.ACTIONS[id], G.STRINGS.ACTIONS[id] = action, label
        return action
    end, function(name, handler)
        assert(name == graph.name and handler.action == G.ACTIONS.JEV_LEVEL_MOUND)
        graph.actionhandlers[handler.action] = handler
    end)
end

function LAB.start(path, character, token, expected, duo, checkpoint_user)
    duo_mode=duo
    assert(#AllPlayers == 0 and TheWorld.ismastersim)
    if duo == "trio" then
        LAB.track_local_birds(TheWorld.components.birdspawner, AllPlayers)
    end
    package.path = package.path .. ";" .. path .. "/?.lua"
    local Server = require("jev_companion_server")
    local World = require("jev_companion_world")
    local Client = require("jev_companion_client")
    actor = assert(SpawnPrefab(character))
    actor.userid = "KU_LABPLAYER"
    actor.entity:SetCanSleep(false)
    actor:AddComponent("playeractionpicker")
    actor:AddComponent("playercontroller")
    local saved_partner
    if duo then
        assert(character=="wickerbottom")
        local save=actor.OnSave
        actor.OnSave=function(inst,data,...)
            local refs=save and save(inst,data,...)
            if server then data.lab_partner=server:save() end
            return refs
        end
    end
    local file = checkpoint_user or TheNet:GetUserSessionFile(TheNet:GetSessionIdentifier(), actor.userid)
    if expected ~= "" then
        assert(expected == TheNet:GetSessionIdentifier() and file, "Missing bound user or world")
    end
    if file then
        local record
        TheNet:DeserializeUserSession(file, function(ok, data)
            if ok then record = ParseUserSessionData(data) end
        end)
        assert(record and record.prefab == character, "Wrong player session")
        if duo then
            saved_partner=record.data and record.data.lab_partner
        end
        ResumeExistingUserSession(record, actor.GUID)
        actor:DisableLoadingProtection()
    else
        actor:OnNewSpawn()
        TheWorld.components.playerspawner:SpawnAtNextLocation(TheWorld, actor)
    end
    actor.components.inventory:Open()
    if duo == "trio" then LAB.install_level_action(_G, actor) end
    -- Walking across a narrow web can begin and end between RPC samples.
    actor:ListenForEvent("walkoncreep",function()
        local day=TheWorld.state.cycles+1
        web_entries[day]=(web_entries[day] or 0)+1
    end)
    -- The companion transport stops reporting the live actor after death.
    -- Retain the event even if the game's subsequent ghost can respawn.
    local death_sources={hunger=true,starvation=true,fire=true,cold=true,hot=true,overheating=true,
        freezing=true,darkness=true,spider=true,spider_warrior=true,terrorbeak=true,crawlinghorror=true,
        killerbee=true,bee=true,frog=true,hound=true,firehound=true,icehound=true,tallbird=true,
        rabbitking_aggressive=true,knight=true,bishop=true,rook=true,tentacle=true,beefalo=true}
    local death_tick
    actor:ListenForEvent("death",function(inst,data)
        if death then return end
        death_tick=GetTime()
        local cause=data and type(data.cause)=="string" and string.lower(data.cause)
        death={day=TheWorld.state.cycles+1,phase=TheWorld.state.phase,
               web_entries=web_entries[TheWorld.state.cycles+1] or 0,
               players=#AllPlayers,character=inst.prefab,dead=true,health=0,
               death_source=death_sources[cause] and cause or nil,
               world_id=TheNet:GetSessionIdentifier()}
    end)
    -- Native combat emits attacked after applying the lethal delta. Grue
    -- damage can have cause "NIL"; only accept the explicit stimulus.
    actor:ListenForEvent("attacked",function(inst,data)
        if death and death_tick==GetTime() and not death.death_source and inst.components.health:IsDead()
                and data and data.stimuli=="darkness" and (data.damageresolved or 0)>0 then
            death.death_source="darkness"
        end
    end)
    local owner = {GUID=actor.GUID, userid="KU_LABCONTROL", Transform=actor.Transform,
        components=actor.components, entity=actor.entity, IsValid=function() return actor:IsValid() end,
        HasTag=function(_, tag) return actor:HasTag(tag) end}
    local receive=LAB.deferred_channel(function(packet) client:receive(packet) end)
    local function reply(_, packet) receive(packet) end
    local env = World.new(_G,reply,Client.validate_text,function(v) return #encode(v) end,nil,{duo_wicker=duo==true,host_wicker=duo=="trio"})
    if duo then
        -- This isolated offline server has no connected Steam user. Only the
        -- exact native lab actor can own the party, never a network player.
        owner=actor
        env.is_host_manager=function(p) return p==actor and p.userid=="KU_LABPLAYER" end
    else
        env.spawn_buddy = function(_, requested)
            assert(requested == actor.prefab and actor._jev_companion_id == nil)
            return actor
        end
        env.give_flower = nil
    end
    env.map_bind = function() return false,"headless_no_client_map" end
    server = Server.new_team(env)
    if duo and expected~="" then
        assert(saved_partner and saved_partner.buddies and #saved_partner.buddies==(duo=="trio" and 2 or 1),"Missing lab partner snapshot")
        server:load(saved_partner,{})
    end
    client = Client.new_team({
        nonce="lab:" .. tostring(actor.GUID) .. ":" .. tostring(math.floor(GetTime()*1000)),
        now=rawget(_G,"walltime") or GetTime, sim_now=GetTime, paused=function() return false end,
        http_enabled=true, notice=function(s) emit("NOTICE",{text=tostring(s)}) end,
        send=LAB.deferred_channel(function(packet) server:request(owner,packet) end),
        http=function(payload, cb) payload.token=token; rpc(payload,cb) end,
    })
    client.player = owner
    TheWorld:DoPeriodicTask(.1,function() server:tick(); client:tick(false) end)
    emit("READY", {character=actor.prefab, world_id=TheNet:GetSessionIdentifier()})
end

function LAB.save()
    ShardGameIndex:SaveCurrent(function()
        emit("SAVED",{file=TheNet:GetUserSessionFile(TheNet:GetSessionIdentifier(),actor.userid)})
    end,false)
end
