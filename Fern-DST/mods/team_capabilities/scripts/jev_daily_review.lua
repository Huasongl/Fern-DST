-- Only an opted-in local host can pause a particular world. A new world
-- instance (including a rollback) gets a fresh day latch.
local M={}
function M.install(G,settings,notice)
    local world,net=G.TheWorld,G.TheNet
    if type(settings)~="table" or type(settings.session)~="string" or settings.session==""
        or not world or world._jev_daily_review or not net or net:IsDedicated()
        or not net:GetIsHosting() or not world.WatchWorldState or not world.DoTaskInTime then return end
    local session=(world.meta and world.meta.session_identifier)
        or (net.GetSessionIdentifier and net:GetSessionIdentifier())
    if settings.session~=session or not net.SetServerPaused then return end
    world._jev_daily_review=true
    local last
    local limit=settings.days==40 and 40 or 20
    world:WatchWorldState("isnight",function(w,night)
        if not night or G.TheWorld~=w or not w.state.cycles then return end
        local day=w.state.cycles+1
        if day>limit or day==last then return end
        last=day
        w:DoTaskInTime(15,function()
            if G.TheWorld~=w or not w.state.isnight or w.state.cycles+1~=day
                or not net:GetIsHosting() or not net:GetIsServerAdmin() or net:IsServerPaused() then return end
            G.print("[FernDailyReview] pause_requested day="..day)
            net:SetServerPaused(true)
            if notice then notice("第"..day.."天已请求暂停，等待复盘。") end
        end)
    end)
    G.print("[FernDailyReview] armed")
    return true
end
return M
