-- Only an opted-in local host can pause a particular world. A new world
-- instance (including a rollback) gets a fresh day latch.
local M={}
-- The host tick sees the authoritative snapshots of both managed roles.
function M.check_death(G,world,client,notice)
    if not world or G.TheWorld~=world or not world._jev_milestone_deaths then return end
    local seen=world._jev_milestone_deaths
    local net=G.TheNet
    if not net:GetIsHosting() or not net:GetIsServerAdmin() then return end
    local died=false
    for id,child in pairs(client and client.children or {}) do
        local b=child.snapshot and child.snapshot.buddy
        if b and b.dead then
            if not seen[id] then died=true end
            seen[id]=true
        elseif b and b.dead==false then
            seen[id]=nil
        end
    end
    if died and not net:IsServerPaused() then
        G.print("[FernDailyReview] death_pause day="..tostring((world.state.cycles or 0)+1))
        net:SetServerPaused(true)
        if notice then notice("队员阵亡，已请求暂停。") end
    end
end

function M.install(G,settings,notice)
    local world,net=G.TheWorld,G.TheNet
    if type(settings)~="table" or type(settings.session)~="string" or settings.session==""
        or not world or world._jev_daily_review or not net or net:IsDedicated()
        or not net:GetIsHosting() or not world.WatchWorldState or not world.DoTaskInTime then return end
    local session=(world.meta and world.meta.session_identifier)
        or (net.GetSessionIdentifier and net:GetSessionIdentifier())
    if settings.session~=session or not net.SetServerPaused then return end
    world._jev_daily_review=true
    local milestones=settings.milestones==true
    if milestones or settings.death then world._jev_milestone_deaths={} end
    local last
    local limit=(settings.days==30 or settings.days==40) and settings.days or 20
    world:WatchWorldState("isnight",function(w,night)
        if not night or G.TheWorld~=w or not w.state.cycles then return end
        local day=w.state.cycles+1
        if day>limit or day==last or (milestones and day~=10 and day~=20) then return end
        last=day
        w:DoTaskInTime(15,function()
            if G.TheWorld~=w or not w.state.isnight or w.state.cycles+1~=day
                or not net:GetIsHosting() or not net:GetIsServerAdmin() or net:IsServerPaused() then return end
            G.print("[FernDailyReview] pause_requested day="..day)
            net:SetServerPaused(true)
            if notice then notice("第"..day.."天已请求暂停，等待复盘。") end
        end)
    end)
    G.print("[FernDailyReview] armed"..(milestones and " milestones=10,20 death=on" or settings.death and " nightly death=on" or ""))
    return true
end
return M
