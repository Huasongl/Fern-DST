-- Only a completed native jump reveals the paired exit. Scoped to this world.
local M={}
function M.new(G,E)
    local links,api={},{}
    local function portal(p)
        if not (p and p:IsValid() and p.prefab=="wormhole" and not p:HasTag("INLIMBO")) then return end
        local t=p.components.teleporter
        if t and not t.migration_data and not t.targetTeleporterTemporary and t:IsActive() then return t end
    end
    local function safe(a)
        local c=a.components
        return a._jev_companion_slot and a._jev_companion_owner and not E.dead(a)
            and G.TheWorld.state.isday and c.health and c.health:GetPercent()>=.6
            and c.hunger and c.hunger:GetPercent()>=.5 and c.sanity
            and c.sanity.current-15>=.45*c.sanity.max
            and not (c.combat and c.combat.target) and not (c.rider and c.rider:IsRiding())
    end
    local function position(p)
        local x,z=E.position(p)
        return {guid=p.GUID,x=x,z=z}
    end
    function api.enrich(perception)
        for _,p in ipairs(perception.pois or {}) do
            if p.prefab=="wormhole" then p.exit=links[p.guid] end
        end
    end
    function api.start(a,q,ts)
        local p=G.Ents[q.args.target_guid]
        if not (G.ACTIONS and G.ACTIONS.JUMPIN and portal(p) and E.distance(a,p)<=10
                and a.sg and not a.sg:HasStateTag("busy") and a.components.locomotor
                and safe(a) and ts>=(a._jev_jump_after or 0)) then return false,"wormhole_unsafe" end
        local act=G.BufferedAction(a,p,G.ACTIONS.JUMPIN)
        q.entry=p
        q.deadline=ts+10
        act.validfn=function() return not q.expired and safe(a) and portal(p)~=nil end
        act:AddFailAction(function() q.rejected=true end)
        act:AddSuccessAction(function() q.entered=true end)
        if a.components.locomotor:PushAction(act,true)==false then return false,"wormhole_rejected" end
        a._jev_jump_after=ts+60
        return true
    end
    function api.progress(a,q,now)
        if q.rejected or now>=q.deadline then
            q.expired=true
            return "failed",q.rejected and "wormhole_rejected" or "wormhole_arrival_timeout"
        end
        if not q.entered or a.sg:HasStateTag("busy") then return end
        local t=portal(q.entry)
        local dest=t and t.targetTeleporter
        local back=portal(dest)
        if back and back.targetTeleporter==q.entry and E.distance(a,dest)<=6 and E.distance(a,q.entry)>10 then
            links[q.entry.GUID],links[dest.GUID]=position(dest),position(q.entry)
            return "completed","wormhole_arrived",{entry=position(q.entry),exit=position(dest)}
        end
    end
    return api
end
return M
