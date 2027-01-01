local G=GLOBAL
local tonumber,tostring,type,pairs,string,print=G.tonumber,G.tostring,G.type,G.pairs,G.string,G.print
local json=require("json")
local Server=require("jev_companion_server")
local Client=require("jev_companion_client")
local Frames=require("jev_reply_frames")
local World=require("jev_companion_world")
local Presentation=require("jev_companion_presentation")
local UI=require("jev_companion_ui")
local Camera=require("jev_buddy_camera")
local Skills=require("jev_skill_command")
local Pairing=require("jev_bridge_pairing")
local MOD_DIR=type(MODROOT)=="string" and MODROOT or ""
local NS="jev_ai_companion"
require("jev_farm_grid").install(G,AddAction,AddStategraphActionHandler)
Assets={
    Asset("ANIM","anim/skin_deepseek.zip"),
    Asset("ANIM","anim/skin_gemini.zip"),
    Asset("ANIM","anim/skin_kimi.zip"),
}
local config={}
local pairing_version=0
local pairing_loaded=false
do
    local configured,file_cfg=G.pcall(require,"jev_companion_config")
    if configured then
        local valid=Pairing.validate_config(file_cfg)
        if valid then valid.source="config_file";config=valid end
    end
end
local client,bridge_ok_at
local clock=G.walltime or function() return G.GetTime() end
local function game_paused()
    return G.TheNet and G.TheNet:IsServerPaused() or false
end
local function notice(text) if G.ChatHistory then G.ChatHistory:SendCommandResponse("[Companion] "..text) end end
local function log(event,reason,details)
    local row={event=event,reason=reason,version="0.15.0"}
    for key,value in pairs(details or {}) do row[key]=value end
    print("[JEV_COMPANION]"..json.encode(row))
end
local function mod_number(name,default,lo,hi)
    local ok,val=G.pcall(GetModConfigData,name)
    val=ok and tonumber(val) or default
    if not val or val~=val then val=default end
    if val<lo then val=lo elseif val>hi then val=hi end
    return val
end
local function apply_config(cfg)
    config=cfg or {}
    local enabled=Pairing.validate_config(config)~=nil
    if client then client:set_http_enabled(enabled) end
end
local function ensure_pairing_loaded()
    if pairing_loaded or not (G.TheSim and G.TheSim.GetPersistentString) then return end
    pairing_loaded=true
    local version=pairing_version
    Pairing.load(G,"jev_buddy_bridge_v1","jev_companion_config",function(loaded)
        if version~=pairing_version then return end
        apply_config(loaded)
    end)
end
AddPrefabPostInit("wilson",function(inst) Presentation.attach(G,inst) end)
AddPlayerPostInit(function(inst) Presentation.attach(G,inst) end)
AddPrefabPostInit("beef_bell",function(inst)
    if G.TheWorld.ismastersim then require("jev_beefalo_bell").attach(inst) end
end)
local function protect_built_salvage(inst)
    if not G.TheWorld.ismastersim then return end
    inst:ListenForEvent("onbuilt",function(house) house._jev_player_house=true end)
    local save,load=inst.OnSave,inst.OnLoad
    inst.OnSave=function(house,data,...)
        if house._jev_player_house then data.jev_player_house=true end
        if save then return save(house,data,...) end
    end
    inst.OnLoad=function(house,data,...)
        if data and data.jev_player_house then house._jev_player_house=true end
        if load then return load(house,data,...) end
    end
end
AddPrefabPostInit("pighouse",protect_built_salvage)
AddPrefabPostInit("pighead",protect_built_salvage)
AddPrefabPostInit("trap",function(inst)
    if G.TheWorld.ismastersim then require("jev_nextgen_primitives").attach_trap(inst) end
end)
AddPrefabPostInit("treasurechest",function(inst)
    if G.TheWorld.ismastersim then require("jev_home_farm").attach_storage(inst) end
end)
for _,id in ipairs({"zx_granary_veggie","zx_granary_meat"}) do
    AddPrefabPostInit(id,function(inst)
        if G.TheWorld.ismastersim then require("jev_companion_storage").attach_granary(inst) end
    end)
end
local next_frame_log=0
local function frame_log(reason,size)
    if clock()<next_frame_log then return end
    next_frame_log=clock()+30
    log("reply_transport",reason,{bytes=size})
end
local function install_server(world)
    if not world.ismastersim or world.components.jev_companion_persistence then return end
    world:AddComponent("jev_companion_persistence")
    local team=GetModConfigData("buddy_team") or "host_wicker_squad"
    local auto=(GetModConfigData("buddy_start") or "auto")=="auto"
    local opts={
        host_wicker=(team=="host_wicker_squad" or team=="host_wicker_trio") and auto,
        duo_wicker=team=="host_duo_wicker" and auto,
        solo_wicker=team=="host_wicker" and auto,
        host_wendy=(team=="host_wendy" or team=="host_duo" or team=="host_duo_wicker") and auto,
        scan_radius=mod_number("scan_radius",20,10,25),
        action_delay_ms=mod_number("action_delay_ms",0,0,1000),
    }
    world.components.jev_companion_persistence.server=Server.new_team(World.new(G,function(player,packet)
        local body=json.encode(packet)
        local count,reason=Frames.send(body,function(part)
            G.SendModRPCToClient(GetClientModRPC(NS,"reply"),player.userid,part)
        end)
        if not count then frame_log(reason,#body)
        elseif count>1 then frame_log("fragmented",#body) end
    end,Client.validate_text,function(value) return #json.encode(value) end,function(event,details) log(event,nil,details) end,opts))
end
AddPrefabPostInit("forest",install_server)
AddPrefabPostInit("cave",install_server)
AddPrefabPostInit("world",install_server)
local function get_server()
    local persistence=G.TheWorld and G.TheWorld.components.jev_companion_persistence
    return persistence and persistence.server
end
local function ensure_client()
    local player=G.ThePlayer
    if not player or not player:IsValid() then return end
    ensure_pairing_loaded()
    if client and client.player==player then return client end
    local enabled=Pairing.validate_config(config)~=nil
    bridge_ok_at=nil
    client=Client.new_team({nonce=tostring(player.GUID)..":"..string.format("%.0f",clock()*1000),now=clock,sim_now=G.GetTime,paused=game_paused,http_enabled=enabled,
        skill_offer=function(obs,control) return Skills.offer(G,obs,control,clock()) end,
        skill_apply=function(obs,control,choice) return Skills.apply(G,obs,control,choice,notice,clock()) end,
        notice=notice,send=function(q) G.SendModRPCToServer(GetModRPC(NS,"request"),json.encode(q)) end,
        http=function(payload,callback)
            local active=Pairing.validate_config(config)
            if not active then callback(nil);return end
            payload.token=active.token
            local encode=json.encode_compliant or json.encode
            local body=encode(payload)
            G.TheSim:QueryServer(active.url,function(raw,ok,code)
                if not ok or code~=200 then callback(nil);return end
                local decoded,result=G.pcall(json.decode,raw)
                if decoded and type(result)=="table" and result.session_id==payload.session_id
                    and result.sequence==payload.sequence and client and client.player==player then
                    bridge_ok_at=clock()
                end
                callback(decoded and result or nil)
            end,"POST",body)
        end})
    client.reply_frame=Frames.receiver(clock)
    client.player=player;return client
end
AddModRPCHandler(NS,"request",function(player,encoded)
    if type(encoded)~="string" or #encoded>4096 then return end
    local ok,q=G.pcall(json.decode,encoded)
    local service=get_server()
    if ok and service then
        local handled,error=G.pcall(function() service:request(player,q) end)
        if not handled then log("rpc_error",tostring(error):sub(1,200)) end
    end
end)
AddClientModRPCHandler(NS,"reply",function(encoded)
    if not client then return end
    local body,reason=client.reply_frame(encoded)
    if reason then frame_log(reason,type(encoded)=="string" and #encoded or 0) end
    if not body then return end
    local ok,packet=G.pcall(json.decode,body)
    if ok then client:receive(packet) else frame_log("decode_failed",#body) end
end)
UI.install(G,AddClassPostConstruct,ensure_client)
AddClassPostConstruct("screens/chatinputscreen",function(screen)
    local run=screen.Run
    screen._jev_companion_accepts_chat=function(text)
        return client and client.player==G.ThePlayer and client:accepts_chat(text)
    end
    screen.Run=function(self,...)
        local text=self.chat_edit:GetString():match("^%s*(.-)%s*$")
        local p_matched,p_action,p_cfg,p_err=Pairing.parse(text,"/buddy",8766,false)
        if p_matched then
            if p_err then notice(p_err);return end
            if p_action=="pair" then
                pairing_version=pairing_version+1
                pairing_loaded=true
                p_cfg.source="persistent"
                Pairing.save(G,"jev_buddy_bridge_v1",p_cfg)
                apply_config(p_cfg)
                ensure_client()
                notice("已配对本机伙伴桥接（127.0.0.1:"..tostring(p_cfg.port).."，"..Pairing.mask(p_cfg.token).."），已立即生效，工坊更新不会覆盖。")
            elseif p_action=="unpair" then
                pairing_version=pairing_version+1
                pairing_loaded=true
                Pairing.clear(G,"jev_buddy_bridge_v1")
                apply_config(nil)
                notice("已解除本机伙伴桥接配对并停止本机桥接请求。")
            elseif p_action=="setup" then
                if MOD_DIR~="" then
                    notice("模组目录："..MOD_DIR)
                else
                    notice("模组目录：请在 Steam 创意工坊目录 steamapps/workshop/content/322330/ 下找到本模组文件夹。")
                end
                notice("Fern-DST: Team Capabilities 仓库版先运行 Setup.cmd，再运行 Play.cmd。")
                notice("创意工坊版先运行 1_install_agent.bat，再运行 2_run_buddy.bat。")
            elseif p_action=="status" then
                ensure_pairing_loaded()
                local active=Pairing.validate_config(config)
                if not active then
                    notice("本机伙伴桥接：未配对（输入 /buddy setup 查看安装目录，或使用 /buddy pair <token> 配对）。")
                else
                    notice("本机伙伴桥接：已配对（127.0.0.1:"..tostring(active.port).."，"
                        ..Pairing.mask(active.token).."，来源："
                        ..(config.source=="persistent" and "本地持久化" or "配置文件").."）。")
                end
            end
            return
        end
        local command=text:match("^/buddy%s+(.+)$")
        if command and (command=="skill" or command:match("^skill%s+")) then
            local ok=G.pcall(function() Skills.command(G,command,notice,clock()) end)
            if not ok then notice("技能状态未确认，请先查看原版技能树。") end
            return
        end
        if command and (command=="cam" or command:match("^cam%s+")) then
            local mode=command:match("^cam%s+(.+)$") or "next"
            if not Camera.watch(G,mode) then notice("/buddy cam 1|2|3|4|next|auto|off") end
            return
        end
        local controller=ensure_client()
        if text=="/buddy" or command then if controller then controller:command(command or "help") end;return end
        if controller and not text:match("^/") then controller:chat(text) end
        return run(self,...)
    end
end)
AddSimPostInit(function()
    if not G.TheWorld then return end
    if not (G.TheNet and G.TheNet:IsDedicated()) then ensure_pairing_loaded() end
    local server=get_server()
    log("loaded",G.TheWorld.ismastersim and "server" or "client")
    local world=G.TheWorld
    local frontend=G.TheFrontEnd
    local next_start_tick=0
    local local_client=G.TheNet and not G.TheNet:IsDedicated()
    if local_client then Camera.install(G) end
    local start,checked
    if frontend and frontend.StartUpdatingWidget and not (G.TheNet and G.TheNet:IsDedicated()) then
        local heartbeat={enabled=true,OnUpdate=function()
            if game_paused() and client and client.player==G.ThePlayer and client.player:IsValid() then
                client:tick(true)
            end
        end}
        frontend:StartUpdatingWidget(heartbeat)
        world:ListenForEvent("onremove",function()
            heartbeat.enabled=false
            frontend:StopUpdatingWidget(heartbeat)
        end)
    end
    -- The simulation scheduler itself stops while the server is paused.
    world:DoPeriodicTask(.1,function()
        if server then
            local ok,error=G.pcall(function() server:tick() end)
            if not ok then log("tick_error",tostring(error):sub(1,200)) end
        end
        -- Wait for the host HUD before checking room ownership and local pairing.
        if local_client and (not checked or start) and G.ThePlayer and G.ThePlayer:IsValid()
            and G.ThePlayer.HUD and not game_paused() and clock()>=next_start_tick then
            local now=clock()
            next_start_tick=now+.5
            local ok=G.pcall(function()
                if not checked then
                    checked=true
                    start=require("jev_buddy_start").host(G,GetModConfigData,notice)
                end
                if start then
                    local c=ensure_client()
                    if c then start(c,now,bridge_ok_at~=nil and now-bridge_ok_at<3) end
                end
            end)
            if not ok then
                start=nil
                notice("Fern-DST: Team Capabilities 启动异常，仍可手动召唤。")
            end
        end
        if client and client.player:IsValid() and not game_paused() then
            local ok,error=G.pcall(function() client:tick() end)
            if not ok then log("client_error",tostring(error):sub(1,200)) end
        end
    end)
end)
