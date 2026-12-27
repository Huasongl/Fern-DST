-- Client-only spectator camera. Never change the player, simulation or streaming radius.
local M={}
local names={"肥鱼","小克","阿吉","小妮"}
local slots={["肥鱼"]=1,["小克"]=2,["阿吉"]=3,["小妮"]=4,["米妮"]=4}
local actors={"wendy","wilson","winona","wathgrithr"}
local INTERVAL=180
local function valid(a) return a and a:IsValid() and a.Transform end

-- Only follow named mod companions, never a player using the same character.
-- Leave a margin inside the host's loaded neighbourhood. Use hysteresis on exit.
local function nearby(G,host,current)
    local x,y,z=host.Transform:GetWorldPosition()
    local owner=host.prefab=="wendy" and 1 or 2
    local cast={[owner]=host}
    for _,a in ipairs(G.TheSim:FindEntities(x,y,z,32,nil,{"INLIMBO","playerghost","FX"})) do
        local net=a._jev_companion_displayname
        local i=net and slots[net:value()]
        if i and i~=owner and (a.prefab==actors[i] or (i==2 and a.prefab=="wickerbottom")) and valid(a) and not a:IsAsleep()
            and not a:HasTag("playerghost") and a.entity:IsVisible()
            and (not a.userid or a.userid=="")
            and a:GetDistanceSqToInst(host)<=(a==current and 32*32 or 26*26) then
            cast[i]=a
        end
    end
    return cast
end

local function next_slot(cast,index)
    for n=1,4 do
        local i=(index+n-1)%4+1
        if cast[i] then return i end
    end
    return index
end

function M.install(G)
    local world=G.TheWorld
    if not world or not G.TheInput or not G.TheNet or G.TheNet:IsDedicated() then return end
    if world._jev_camera then return world._jev_camera end
    local c={index=2,owner=2,interval=INTERVAL}
    local function detach()
        if c.actor and c.onlost and c.actor:IsValid() then
            world:RemoveEventCallback("onremove",c.onlost,c.actor)
        end
        c.actor=nil
    end
    local function restore()
        local cam=c.cam
        if cam and cam==G.TheCamera and c.actor and cam.target==c.actor then
            local back=valid(c.back) and c.back or G.TheFocalPoint or G.ThePlayer
            if valid(back) then cam:SetTarget(back);cam:Snap() end
        end
        detach()
    end
    -- A network despawn can happen between two camera ticks.
    c.onlost=restore
    local function stop()
        if c.job then c.job:Cancel();c.job=nil end
        restore()
        if c.label then c.label:Kill();c.label=nil end
        c.index,c.mode,c.text,c.cam,c.host,c.back=c.owner,nil,nil,nil,nil,nil
    end
    local function show(i,a)
        local cam=c.cam
        if i==c.owner then restore()
        elseif c.actor~=a then
            detach()
            c.actor=a
            world:ListenForEvent("onremove",c.onlost,a)
            cam:SetTarget(a)
            cam:Snap()
        end
        local text=(c.mode=="auto" and "轮播" or "跟看").." · "..names[i]
        if i==c.owner and type(c.mode)=="number" and c.mode~=c.owner then
            text="等待"..names[c.mode].."靠近 · "..names[c.owner].."视角"
        elseif i~=c.owner then text=text.."    |    状态栏 · "..names[c.owner] end
        if text~=c.text then
            c.text=text
            if c.label then c.label:SetString(text) end
            print("[BuddyCamera]",text)
        end
    end
    local function tick()
        if G.TheWorld~=world or G.ThePlayer~=c.host or not valid(c.host) or G.TheCamera~=c.cam
            or not c.host.HUD or c.cam.cutscene then stop();return end
        -- Yield to vanilla camera effects and other mods.
        if c.cam.target~=c.back and c.cam.target~=c.actor then stop();return end
        if c.actor and c.cam.target~=c.actor then stop();return end
        local cast=nearby(G,c.host,c.actor)
        local now=G.GetTime()
        if c.mode=="next" then
            c.mode=next_slot(cast,c.index)
            if c.mode==c.owner then stop();return end
        end
        if c.mode=="auto" then
            if now>=c.deadline then
                c.index=next_slot(cast,c.index)
                c.deadline=now+c.interval
            elseif not cast[c.index] then
                -- Keep the scheduled switch even if a remote actor unloads.
                c.index=c.owner
            end
        else c.index=c.mode end
        local i=cast[c.index] and c.index or c.owner
        show(i,cast[i])
    end
    local function safe_tick()
        local ok,err=pcall(tick)
        if not ok then stop();print("[BuddyCamera] stopped",tostring(err)) end
        return ok
    end
    function c.select(mode,initial)
        if not initial then c.manual=true end
        c.owner=G.ThePlayer and G.ThePlayer.prefab=="wendy" and 1 or 2
        mode=slots[mode] or tonumber(mode) or mode
        if mode=="off" or mode==c.owner then stop();return true end
        if mode~="next" and mode~="auto" and not names[mode] then return false end
        if not c.job then
            local host,cam=G.ThePlayer,G.TheCamera
            if not valid(host) or not host.HUD or not cam or cam.cutscene or not valid(cam.target) then return false end
            if cam.target~=host and cam.target~=G.TheFocalPoint then return false end
            c.cam,c.host,c.back=cam,host,cam.target
            c.index=c.owner
            if host.HUD.controls then
                local Text=require("widgets/text")
                c.label=host.HUD.controls:AddChild(Text(G.UIFONT,30,""))
                c.label:SetHAnchor(G.ANCHOR_MIDDLE)
                c.label:SetVAnchor(G.ANCHOR_TOP)
                c.label:SetPosition(0,-46,0)
                c.label:SetColour(1,.9,.64,1)
                c.label:SetClickable(false)
            end
            c.job=world:DoPeriodicTask(.25,safe_tick)
        end
        c.mode,c.deadline=mode,initial and G.GetTime()+c.interval or 0
        return safe_tick()
    end
    local input=G.TheInput
    local handler=input:AddKeyUpHandler(G.KEY_F8,function()
        local screen=G.TheFrontEnd and G.TheFrontEnd:GetActiveScreen()
        if G.TheWorld~=world or not screen or screen.name~="HUD" then return end
        if input:IsKeyDown(G.KEY_CTRL) then stop()
        elseif input:IsKeyDown(G.KEY_SHIFT) then c.select(c.mode=="auto" and "off" or "auto")
        else c.select("next") end
    end)
    world:ListenForEvent("onremove",function()
        if handler then handler:Remove() end
        stop()
        world._jev_camera=nil
    end)
    world._jev_camera=c
    return c
end

function M.watch(G,mode)
    local c=M.install(G)
    return c and c.select(mode)
end
return M
