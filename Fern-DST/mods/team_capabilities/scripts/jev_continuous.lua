-- Short native work/collection chains owned by a single live server request.
local M={}
local staples={log=true,pinecone=true,acorn=true,twigs=true,cutgrass=true,cutreeds=true,
    flint=true,goldnugget=true,rocks=true,nitre=true,ice=true,charcoal=true,silk=true,spidergland=true,
    berries=true,berries_juicy=true,carrot=true,petals=true,froglegs=true,meat=true,smallmeat=true,
    monstermeat=true,drumstick=true}
local function allowed(E,a,r,q)
    local delay=type(E.action_delay_ms)=="function" and E.action_delay_ms() or E.action_delay_ms
    if not r or r.active~=q or r.buddy~=a or r.lease_expired or r.escape
        or not (r.is_self and r.host_return or not r.is_self and r.portal_auto)
        or not a:IsValid() or E.dead(a) or (tonumber(delay) or 0)>0 then return false end
    local c=a.components
    if c.health and c.health.currenthealth<20 then return false end
    if c.hunger and c.hunger.current<=15 then return false end
    if c.temperature then
        local temp=c.temperature:GetCurrent()
        if temp<=3 or temp>=67 then return false end
    end
    if a.LightWatcher and not a.LightWatcher:IsInLight() then return false end
    return not E.threats or #E.threats(a,r)==0
end

-- Queue the next native swing at the same stategraph frame as held input.
-- No direct Workable calls, animation skips or synthetic keyboard events.
function M.work(G,E,a,q,r,tool,first)
    local e,kind=q.work_target,q.args.work
    local chop=kind=="CHOP"
    local function next_swing()
        if not q.repeat_pending then return end
        q.repeat_pending=nil
        if not allowed(E,a,r,q) or not e:IsValid() or e:HasTag("stump") or e:HasTag("fire")
            or e.components.workable~=q.work_component or not q.work_component:CanBeWorked()
            or q.work_component:GetWorkLeft()<=0 or not tool:IsValid()
            or a.components.inventory:GetEquippedItem(G.EQUIPSLOTS.HANDS)~=tool
            or (tool.components.finiteuses and tool.components.finiteuses:GetPercent()<=0)
            or not tool.components.tool or not tool.components.tool:CanDoAction(G.ACTIONS[kind])
            or a:GetBufferedAction() or not a.sg:HasStateTag(chop and "chopping" or "mining")
            or a.sg:HasStateTag(chop and "prechop" or "premine") or E.distance(a,e)>4
            or not e:IsActionValid(G.ACTIONS[kind]) or not G.CanEntitySeeTarget(a,e) then return end
        local action=G.BufferedAction(a,e,G.ACTIONS[kind],tool)
        if not action:IsValid() then return end
        q.work_before=q.work_component:GetWorkLeft()
        if q.ice_stage then q.ice_stage=e.stage end
        q.native_succeeded=nil
        action.options.no_predict_fastforward=true
        M.work(G,E,a,q,r,tool,action)
        a:PushBufferedAction(action)
    end
    first:AddSuccessAction(function()
        q.native_succeeded=true
        q.swings=(q.swings or 0)+1
        local w=q.work_component
        if r.active~=q or not e:IsValid() or e.components.workable~=w or w:GetWorkLeft()<=0
            or w:GetWorkLeft()>=q.work_before or q.swings>=24 or E.now()-q.started>=12 then return end
        local frame=chop and a:HasTag("woodcutter") and 10 or 14
        local wait=frame*G.FRAMES-a.sg:GetTimeInState()
        q.repeat_pending=true
        a:DoTaskInTime(math.max(G.FRAMES,wait),next_swing)
    end)
    first:AddFailAction(function() q.native_failure="native_action_failed" end)
end

-- Juicy bushes drop their harvest on the ground instead of giving it to
-- the picker. This applies to the first bush and to a later batch target.
function M.start_collect(E,a,q,t)
    q.berry=nil
    local receipt=t.kind=="pick" and E.nursery_pick and E.nursery_pick(a,t)
    q.nursery_receipt=receipt
    if t.kind~="pick" or t.prefab~="berrybush_juicy" or t.product~="berries_juicy" then
        return E.collect(a,t,receipt and receipt.confirm)
    end
    local b={x=t.x,z=t.z,tried={},started=E.now()}
    q.berry=b
    return E.collect(a,t,function()
        b.picked_at=E.now()
        if receipt then receipt.confirm() end
    end,function() b.failed=true end)
end

local function harvest(E,a,r,q,now)
    local b=q.berry
    local gained=E.count(a,q.product)-q.before
    if gained>=3 then return "completed" end
    if not b.picked_at then
        if b.failed then return "failed","berry_pick_failed" end
        if now-b.started>=8 then return "failed","berry_pick_timeout" end
        return
    end
    if not allowed(E,a,r,q) then return "failed","berry_pickup_unsafe" end
    if now-b.picked_at>=6 then return "failed","berry_pickup_timeout" end
    if b.pending then
        if gained>b.pending.before then
            b.pending=nil
        elseif b.pending.failed then
            b.pending=nil
        elseif now-b.pending.at>=2.5 then
            return "failed","berry_pickup_timeout"
        else
            return
        end
    end
    if now-b.picked_at<.35 or a:GetBufferedAction() or a.sg:HasStateTag("busy")
        or (b.next_scan and now<b.next_scan) then return end
    b.next_scan=now+.2
    local reason="berry_drop_missing"
    for _,t in ipairs(E.juicy_drops(a,b.x,b.z)) do
        if not t.can_take then
            reason="berry_inventory_full"
        elseif b.tried[t.guid] then
            reason="berry_pickup_failed"
        elseif t.distance<=6 and E.valid_point(a,t.x,t.z,6) and E.clear_collect_path(a,t) then
            local attempt={at=now,before=gained}
            b.tried[t.guid]=true
            if E.collect(a,t,nil,function() attempt.failed=true end)~=false then
                b.pending=attempt
                return
            end
            reason="berry_pickup_failed"
        else
            reason="berry_path_blocked"
        end
    end
    -- Allow time for the fruit to fall, bounce and merge into a stack.
    if now-b.picked_at>=1.5 then return "failed",reason end
end

function M.collect(E,a,r,q,now)
    local args=q.args or {}
    local ids=args.follow_guids
    if type(ids)~="table" or #ids==0 or #ids>3 or not staples[args.main_product]
        or type(args.goal_count)~="number" or args.goal_count<1 or args.goal_count>1000 then return end
    local picked=q.picked or {}
    q.picked=picked
    if not q.wait_next then
        picked[#picked+1]=q.current_guid or args.target_guid
        q.wait_next=true
    end
    if not allowed(E,a,r,q) or now-q.started>5 or a.components.inventory:IsFull()
        or (a.components.hunger and a.components.hunger.current<25) then return end
    if a:GetBufferedAction() or a.sg:HasStateTag("busy") then return true end
    for i=(q.next_id or 1),#ids do
        q.next_id=i+1
        local id=ids[i]
        local t=type(id)=="number" and E.collect_target(a,id)
        if t and not t.set_aside and staples[t.product] and t.can_take and t.distance<=6 and E.valid_point(a,t.x,t.z,6)
            and (t.x-q.origin_x)^2+(t.z-q.origin_z)^2<=16
            and (t.product~=args.main_product or E.count(a,t.product)<args.goal_count)
            and E.clear_collect_path(a,t) then
            local before=E.count(a,t.product)
            if M.start_collect(E,a,q,t)~=false then
                q.current_guid=id
                q.product=t.product
                q.before=before
                q.wait_next=nil
                return true
            end
        end
    end
end
-- Preserve the original deadline and receipts for ordinary collection.
function M.progress_collect(E,a,r,q,now)
    local delta=E.count(a,q.product)-q.before
    local gained=delta>0
    if gained and q.nursery_receipt then q.nursery_receipt.received(q.product,delta) end
    if q.berry then
        local status,reason=harvest(E,a,r,q,now)
        if not status then return end
        q.berry=nil
        if status=="failed" and not gained then
            if q.picked then return "completed","inventory_increased",{picked=q.picked} end
            return "failed",reason
        end
    end
    if gained then
        if not M.collect(E,a,r,q,now) then
            return "completed","inventory_increased",q.picked and {picked=q.picked} or nil
        end
    elseif q.picked and now-q.started>=7.5 then
        return "completed","inventory_increased",{picked=q.picked}
    elseif now-q.started>=8 then
        return "failed","action_timeout"
    end
end
return M
