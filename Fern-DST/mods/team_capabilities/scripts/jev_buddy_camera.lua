-- Client-only spectator camera. Never change the player, simulation or streaming radius.
local M={}
local names={"肥鱼","小克","阿吉","米妮"}
local slots={["肥鱼"]=1,["小克"]=2,["阿吉"]=3,["米妮"]=4}
local actors={"wendy","wilson","winona","wathgrithr"}
local INTERVAL=30
local function valid(a) return a and a:IsValid() and a.Transform end

-- Only follow named mod companions, never a player using the same character.
-- Leave a margin inside the host's loaded neighbourhood. Use hysteresis on exit.
local function nearby(G,host,current)
    local x,y,z=host.Transform:GetWorldPosition()
    local cast={[2]=host}
    for _,a in ipairs(G.TheSim:FindEntities(x,y,z,32,nil,{"INLIMBO","playerghost","FX"})) do
        local net=a._jev_companion_displayname
        local i=net and slots[net:value()]
        if i and i~=2 and a.prefab==actors[i] and valid(a) and not a:IsAsleep()
            and not a:HasTag("playerghost") and a.entity:IsVisible()
            and (not a.userid or a.userid=="")
            and a:GetDistanceSqToInst(host)<=(a==current and 32*32 or 26*26) then
            cast[i]=a
        end
    end
    return cast
end

local function activity(a)
    local anim=a.AnimState
    if anim then
        for _,name in ipairs({"atk","attack","chop_loop","pickaxe_loop","mine_loop","build_loop","construct","pickup","forage_loop"}) do
            if anim:IsCurrentAnimation(name) then return 2 end
        end
    end
    return a:HasTag("moving") and 1 or 0
end

local function next_slot(cast,index,auto,scores)
    local best,rank=2,-1
    for n=1,3 do
        local i=(index+n-1)%4+1
        if cast[i] then
            if not auto then return i end
            local score=scores[i] or 0
            if score>rank then best,rank=i,score end
        end
    end
    return best
end

function M.install(G)
    local world=G.TheWorld
    if not world or not G.TheInput or not G.TheNet or G.TheNet:IsDedicated() then return end
    if world._jev_camera then return world._jev_camera end
    local c={index=2}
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
        c.index,c.mode,c.text,c.cam,c.host,c.back=2,nil,nil,nil,nil,nil
    end
    local function show(i,a)
        local cam=c.cam
        if i==2 then restore()
        elseif c.actor~=a then
            detach()
            c.actor=a
            world:ListenForEvent("onremove",c.onlost,a)
            cam:SetTarget(a)
            cam:Snap()
        end
        local text=(c.mode=="auto" and "轮播" or "跟看").." · "..names[i]
        if i==2 and type(c.mode)=="number" and c.mode~=2 then
            text="等待"..names[c.mode].."靠近 · 小克视角"
        elseif i~=2 then text=text.."    |    状态栏 · 小克" end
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
            c.mode=next_slot(cast,c.index,false)
            if c.mode==2 then stop();return end
        end
        if c.mode=="auto" then
            for i,a in pairs(cast) do
                local rank=activity(a)
                if rank>0 then c.scores[i]=rank;c.untils[i]=now+5 end
                if (c.untils[i] or 0)<now then c.scores[i]=nil end
            end
            if now>=c.deadline or not cast[c.index] then
                c.index=next_slot(cast,c.index,true,c.scores)
                c.deadline=now+INTERVAL
            end
        else c.index=c.mode end
        local i=cast[c.index] and c.index or 2
        show(i,cast[i])
    end
    local function safe_tick()
        local ok,err=pcall(tick)
        if not ok then stop();print("[BuddyCamera] stopped",tostring(err)) end
        return ok
    end
    function c.select(mode)
        mode=slots[mode] or tonumber(mode) or mode
        if mode=="off" or mode==2 then stop();return true end
        if mode~="next" and mode~="auto" and not names[mode] then return false end
        if not c.job then
            local host,cam=G.ThePlayer,G.TheCamera
            if not valid(host) or not host.HUD or not cam or cam.cutscene or not valid(cam.target) then return false end
            if cam.target~=host and cam.target~=G.TheFocalPoint then return false end
            c.cam,c.host,c.back=cam,host,cam.target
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
        c.mode,c.deadline,c.scores,c.untils=mode,0,{},{}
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
