local json = require("json")
local encode = json.encode_compliant or json.encode
local LAB = {}
rawset(_G, "LAB", LAB)
local actor, client, server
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

function LAB.start(path, character, token, expected)
    assert(#AllPlayers == 0 and TheWorld.ismastersim)
    package.path = package.path .. ";" .. path .. "/?.lua"
    local Server = require("jev_companion_server")
    local World = require("jev_companion_world")
    local Client = require("jev_companion_client")
    actor = assert(SpawnPrefab(character))
    actor.userid = "KU_LABPLAYER"
    actor.entity:SetCanSleep(false)
    actor:AddComponent("playeractionpicker")
    actor:AddComponent("playercontroller")
    local file = TheNet:GetUserSessionFile(TheNet:GetSessionIdentifier(), actor.userid)
    if expected ~= "" then
        assert(expected == TheNet:GetSessionIdentifier() and file, "Missing bound user or world")
    end
    if file then
        local record
        TheNet:DeserializeUserSession(file, function(ok, data)
            if ok then record = ParseUserSessionData(data) end
        end)
        assert(record and record.prefab == character, "Wrong player session")
        ResumeExistingUserSession(record, actor.GUID)
        actor:DisableLoadingProtection()
    else
        actor:OnNewSpawn()
        TheWorld.components.playerspawner:SpawnAtNextLocation(TheWorld, actor)
    end
    actor.components.inventory:Open()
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
    local env = World.new(_G,reply,Client.validate_text,function(v) return #encode(v) end)
    env.spawn_buddy = function(_, requested)
        assert(requested == actor.prefab and actor._jev_companion_id == nil)
        return actor
    end
    env.give_flower = nil
    env.map_bind = function() return false,"headless_no_client_map" end
    server = Server.new_team(env)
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
