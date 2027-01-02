-- One flow per world/client. Only the local controller wake-up may repeat.
local M={}
local roles={
    {id="buddy1",name="肥鱼",prefab="wendy"},
    {id="buddy2",name="小克",prefab="wilson"},
    {id="buddy3",name="阿吉",prefab="winona"},
    {id="buddy4",name="小妮",prefab="wathgrithr"},
}
local librarian={id="buddy2",name="小克",prefab="wickerbottom"}
local delays={8,20,30}
local function busy(control)
    return control.enabled or control.mode=="autonomous" or control.revision~=0
        or control.request_kind or control.instruction or next(control.messages or {})
end

function M.new(options)
    local mode,goal=options.mode,options.goal
    local wicker=options.team=="host_wicker_squad"
    local solo=options.team=="host_wendy"
    local pair=options.team=="host_duo" or options.team=="host_duo_wicker"
    local host_id=(solo or pair) and "buddy1" or wicker and "buddy2" or nil
    if options.team=="host_duo_wicker" and options.host_prefab==librarian.prefab then
        host_id=librarian.id
    end
    local size=(wicker or options.team=="squad") and 4 or (pair or options.team=="duo") and 2 or (solo or options.team=="feiyu") and 1 or 0
    local expected={}
    local roster=roles
    if wicker or options.team=="host_duo_wicker" then
        roster={roles[1],librarian,roles[3],roles[4]}
    end
    if options.team=="host_wicker_trio" then
        host_id,size,roster=librarian.id,3,{roles[1],librarian,roles[4]}
    end
    if options.team=="host_wicker" then
        host_id,size,roster=librarian.id,1,{librarian}
    end
    for i=1,size do expected[roster[i].id]=roster[i] end
    local flow={done=false}
    local attempts,total,next_wake=0,0,-math.huge
    local synced,deadline,pending,client_ref
    local issued={}

    function flow:tick(client,now,online,wake,notice)
        if mode~="controller" and mode~="summon" and mode~="auto" then return end
        if not online then
            if now>=next_wake and attempts<#delays and total<6 then
                attempts,total=attempts+1,total+1
                next_wake=now+delays[attempts]
                wake()
            elseif now>=next_wake and (attempts==#delays or total>=6) then
                next_wake=math.huge
                notice("本机伙伴后台未连接，请检查启动助手和配对设置。")
            end
            return
        end
        if next_wake==math.huge then next_wake=now+delays[1] end
        attempts=0
        if mode=="controller" or self.done or not client then return end
        local function stop(text)
            self.done=true
            if text then notice(text) end
        end
        if size==0 then return stop("未识别伙伴组合，已跳过自动召唤。") end
        if client_ref and client~=client_ref then return stop() end
        client_ref=client

        -- A pause also increments revision, even if no member is enabled now.
        if busy(client.control) or next(client.deleting) or #client.summon_queue>0
            or (client.summon_pending and not pending) then return stop() end
        if not deadline then
            deadline=now+15
            client:fetch_roster(function(ok) synced=ok==true end)
            return
        end
        if synced==false or now>=deadline then
            return stop("伙伴名册或绑定未确认，已停止自动启动，请查看伙伴面板。")
        end
        if not synced or client.summon_pending or client.resume_versions then return end

        -- set_autonomy affects every token in the roster, including self.
        local rows={}
        local conflict="伙伴名册或角色与预设不符，已保留当前队伍，请在面板确认。"
        for _,row in ipairs(client.roster) do
            local role=expected[row.id]
            if not role or rows[row.id] or row.is_self or (row.name~=role.name and not (row.id=="buddy4" and row.name=="米妮"))
                or (row.dead and not (host_id and mode=="auto" and row.guid)) then
                return stop(conflict)
            end
            rows[row.id]=row
        end
        for id,c in pairs(client.children) do
            local role=expected[id]
            if not role or (c.team_name~=role.name and not (id=="buddy4" and c.team_name=="米妮")) then return stop(conflict) end
            if busy(c.control) or c.after_intent or (c.snapshot or {}).action then return stop() end
            for _,request in pairs(c.requests) do
                if request.request.op~="state" then return stop() end
            end
        end
        local missing
        for i=1,size do
            local role=roster[i]
            local id=role.id
            local row,c=rows[id],client.children[id]
            if row and row.bound and c and c.token then
                local s=c.snapshot
                if not c:ready() then return end
                local a=s.buddy
                if s.is_self or s.buddy_id~=id or s.buddy_name~=row.name or not a
                    or (a.dead and not (host_id and mode=="auto"))
                    or a.prefab~=role.prefab or not a.guid or a.guid~=row.guid
                    or ((s.owner and s.owner.guid==a.guid or false)~=(id==host_id))
                    or (id==host_id and not s.host_manager) then return stop(conflict) end
            elseif issued[id] or (row and row.bound) or (c and c.token) then
                return stop("伙伴绑定未完成，已停止自动召唤，请在面板确认。")
            else
                missing=missing or role
            end
        end
        if missing then
            pending=missing.id
            issued[pending]=true
            deadline=now+25
            if not client:summon(missing.name.." "..missing.prefab,missing.id==host_id,missing.id) then
                return stop("自动召唤未受理，请在伙伴面板重试。")
            end
            return
        end
        stop()
        if mode=="auto" and type(goal)=="string" and goal:find("%S") then
            client:set_autonomy(true,goal)
        elseif mode=="auto" then
            notice("伙伴已就绪，请在伙伴面板填写自主目标。")
        end
    end
    return flow
end

local goals={
    survive="自主生存，按实际角色备光、找食物、探图和准备装备。能自给后建家、种田做饭、储粮过冬。有队友就共用营地，按位置和余料互补。",
    explore="先保三值和照明，白天探索不同区域，带回营地缺少的基础物资，不反复搜空区。",
    camp="优先建立安全营地，准备科技、石火坑、烹饪锅和仓储，保持稳定食物来源。",
    winter="先保温饱和照明，储粮备冬，安全时收集犬牙，在远离营地处布防。"
}

-- A preset chooses whom to spawn, never their jobs.
function M.default_goal(kind)
    return goals[kind] or goals.survive
end

-- Only the player hosting this world can wake the local controller.
function M.host(G,get,notice)
    local net=G.TheNet
    if not net or net:IsDedicated() or not net:GetIsHosting() then return end
    local mode=get("buddy_start") or "auto"
    if mode=="off" then return end
    local team=get("buddy_team") or "host_wicker_squad"
    local selected=G.ThePlayer and G.ThePlayer.prefab
    local pair=team=="host_duo_wicker"
    if pair and (mode~="auto" or (selected~=roles[1].prefab and selected~=librarian.prefab)) then
        notice("双人托管请选择温蒂或薇克巴顿，并启用召唤并自主生存。未额外召唤。")
        return
    end
    local wicker=team=="host_wicker_squad" or team=="host_wicker_trio" or team=="host_wicker" or (pair and selected==librarian.prefab)
    local wendy=team=="host_wendy" or team=="host_duo" or (pair and selected==roles[1].prefab)
    if not (wendy or wicker or team=="squad" or team=="duo" or team=="feiyu") then
        notice("该队伍选项已移除，请在模组设置中重新选择。四人托管请选房主小克（薇克巴顿）。")
        return
    end
    local goal=M.default_goal(get("buddy_goal"))
    local host=wendy and roles[1] or wicker and librarian
    if wicker and (mode~="auto" or not G.ThePlayer or G.ThePlayer.prefab~=host.prefab) then
        notice("房主小克需要选薇克巴顿和召唤并自主生存。未托管，未额外召唤。")
        return
    end
    if wendy then
        if mode~="auto" or not G.ThePlayer or G.ThePlayer.prefab~="wendy" then
            notice("房主肥鱼需要选温蒂和召唤并自主生存。未托管，未额外召唤。")
            return
        end
    end
    local ok,key=G.pcall(require,"jev_buddy_wake_key")
    if not ok or type(key)~="string" or #key~=64 or not key:match("^%x+$") then
        notice("自动启动未配对，请运行 Windows 安装包的 Install.cmd。仍可手动启动。")
        return
    end
    local flow=M.new({mode=mode,team=team,goal=goal,host_prefab=selected})
    local review=get("duo_review")
    local milestones
    if (team=="host_duo_wicker" or team=="host_duo" or team=="host_wicker" or team=="host_wicker_trio")
        and (review==true or review=="nightly30" or review=="milestones") then
        local session=net.GetSessionIdentifier and net:GetSessionIdentifier()
        local daily=require("jev_daily_review")
        local days=review=="nightly30" and 30 or 20
        if daily.install(G,{session=session,days=days,milestones=review=="milestones",death=true},notice) then milestones=daily end
    elseif team=="host_wicker_squad" or team=="host_wendy" then
        local enabled,settings=G.pcall(require,"jev_local_review_settings")
        if enabled then require("jev_daily_review").install(G,settings,notice) end
    end
    local world,warned=G.TheWorld,false
    local rotation=tonumber(get("buddy_camera_seconds")) or 180
    local auto_camera=team=="host_wicker_squad" and rotation>0
    local function wake()
        G.TheSim:QueryServer("http://127.0.0.1:18766/v1/wake",function(_,success,code)
            if code~=204 and not warned and G.TheWorld==world then
                warned=true
                notice("本机助手未就绪，正在重试。也可手动启动控制器。")
            end
        end,"POST",key)
    end
    return function(client,now,online)
        if G.TheWorld==world and net:GetIsHosting() then
            if milestones then milestones.check_death(G,world,client,notice) end
            flow:tick(client,now,online,wake,notice)
            if auto_camera and flow.done and client and client.children then
                local ready=true
                for i=1,4 do
                    local child=client.children[roles[i].id]
                    if not child or not child.control.enabled or child.control.mode~="autonomous" then ready=false end
                end
                if ready then
                    local cam=require("jev_buddy_camera").install(G)
                    if cam and not cam.manual then
                        cam.interval=rotation
                        if cam.select("auto",true) then auto_camera=false end
                    elseif cam and cam.manual then auto_camera=false end
                end
            end
            if host and not world.ismastersim then
                local role=host
                local child=client and client.children and client.children[role.id]
                local s=child and child.snapshot
                local p=G.ThePlayer
                if p and p.EnableMovementPrediction and s and s.host_manager and s.bound
                    and s.owner and s.buddy and s.owner.guid==s.buddy.guid and p.prefab==role.prefab then
                    local active=child.control.enabled and child.control.mode=="autonomous"
                    if active and p.components.locomotor then
                        p:EnableMovementPrediction(false)
                        p._jev_resume_prediction=true
                    elseif not active and p._jev_resume_prediction then
                        p:EnableMovementPrediction(true)
                        p._jev_resume_prediction=nil
                    end
                end
            end
        end
    end
end

return M
