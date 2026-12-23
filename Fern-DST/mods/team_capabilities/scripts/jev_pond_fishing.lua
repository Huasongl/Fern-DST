-- One real pond fish per order. The normal Wilson state graph drives casting,
-- bites, durability, and landing. Never spawn a fish or add it to inventory here.
local M={}

function M.new(G,E,push,can_equip)
    local F={}
    local radius=math.min(12,E.scan_radius or 12)
    local function held(a)
        return a.components.inventory:GetEquippedItem(G.EQUIPSLOTS.HANDS)
    end
    local function usable(a,item)
        return item and item:IsValid() and item.prefab=="fishingrod"
            and item.components.fishingrod and can_equip(a,item)
    end
    local function rod(a)
        local current=held(a)
        if usable(a,current) then return current end
        return a.components.inventory:FindItems(function(i) return usable(a,i) end)[1]
    end
    local function safe(a)
        local state=G.TheWorld and G.TheWorld.state
        if not state or state.isnight or not (state.isday or state.isdusk)
            or E.dead(a) or (a.LightWatcher and not a.LightWatcher:IsInLight()) then return false end
        local c=a.components
        return not (c.combat and c.combat.target) and #E.threats(a)==0
    end
    local function available(a,p)
        local f=p and p:IsValid() and p.prefab=="pond" and p.components.fishable
        return f and not p.frozen and not f:IsFrozenOver() and p:HasTag("fishable")
            and not p:HasTag("INLIMBO") and E.distance(a,p)<=radius and f:GetFishPercent()>0
    end
    local function shore(a,p)
        local x,z=E.position(p)
        for _,e in ipairs(G.TheSim:FindEntities(x,0,z,6,{"_combat"},{"INLIMBO","FX","player","playerghost"})) do
            if (e.prefab=="frog" or e:HasTag("hostile") or e:HasTag("monster"))
                and not (E.passive_shadow and E.passive_shadow(a,e))
                and not (e.components.health and e.components.health:IsDead())
                and not (e.components.follower and e.components.follower.leader
                    and e.components.follower.leader:HasTag("player")) then return false end
        end
        return true
    end
    function F.scan(a,entities)
        local out={rod=rod(a)~=nil,ponds={}}
        if a.components.inventory:IsFull() then return out end
        for _,p in ipairs(entities) do
            if available(a,p) then
                if not safe(a) then break end
                if shore(a,p) then
                    local x,z=E.position(p)
                    out.ponds[#out.ponds+1]={guid=p.GUID,x=x,z=z,distance=E.distance(a,p)}
                    if #out.ponds==6 then break end
                end
            end
        end
        return out
    end
    local function cast(a,q)
        local action=G.BufferedAction(a,q.pond,G.ACTIONS.FISH,q.rod)
        action.validfn=function()
            return not q.ended and held(a)==q.rod and usable(a,q.rod) and available(a,q.pond)
                and safe(a) and shore(a,q.pond)
        end
        q.stage="casting"
        q.native_succeeded=nil
        return push(a,q,action)
    end
    function F.start(a,q,r)
        local args=q.args or {}
        local hosted=r and a==r.player and a._jev_companion_slot and a._jev_companion_slot.host_manager
            and E.is_host_manager(a)
        if not r or ((r.is_self or a==r.player) and not hosted) or type(args.pond_guid)~="number"
            or not (args.pond_guid>=1 and args.pond_guid<2^53 and args.pond_guid%1==0) then
            return false,"invalid_pond"
        end
        for k in pairs(args) do if k~="pond_guid" then return false,"invalid_pond" end end
        local p=G.Ents[args.pond_guid]
        if not available(a,p) or not safe(a) or not shore(a,p) then return false,"pond_unavailable" end
        if a.components.inventory:IsFull() then return false,"inventory_full" end
        local item=rod(a)
        if not item or item.components.fishingrod:IsFishing() then return false,"rod_unavailable" end
        q.pond,q.rod=p,item
        q.before=E.count(a,"pondfish")
        q.close_pond=function()
            q.ended=true
            local line=item:IsValid() and item.components.fishingrod
            if line and line.target==p and line.fisherman==a and not line:HasCaughtFish() then
                if line:HasHookedFish() then line:Release() else line:StopFishing() end
            end
        end
        if held(a)==item then return cast(a,q) end
        q.stage="equip"
        return push(a,q,G.BufferedAction(a,nil,G.ACTIONS.EQUIP,item))
    end
    function F.progress(a,q)
        if q.native_failure then return "failed",q.native_failure end
        if q.stage=="pickup" and q.native_succeeded and E.count(a,"pondfish")>q.before then
            return "completed","fish_caught",{pond_guid=q.pond.GUID,product="pondfish",count=1}
        end
        if not safe(a) then return "failed","fishing_unsafe" end
        local now=E.now()
        if q.stage=="pickup" then
            if now-q.pickup_at>5 then return "failed","fish_not_collected" end
            return
        end
        if q.stage=="landing" then
            -- Vanilla Collect() reveals the caught entity on shore, including
            -- when this is the last use and the rod disappears during Collect().
            if now-q.landed_at>4 or not q.fish:IsValid() then return "failed","fish_lost" end
            if a.sg:HasStateTag("busy") or a.sg:HasStateTag("catchfish") then return end
            local target=E.collect_target(a,q.fish.GUID)
            if not target or not target.can_take or target.product~="pondfish" or target.distance>3 then
                return "failed","fish_not_collectible"
            end
            q.stage,q.pickup_at,q.native_succeeded="pickup",now,nil
            push(a,q,G.BufferedAction(a,q.fish,G.ACTIONS.PICKUP))
            return
        end
        if q.stage=="equip" and not q.native_succeeded then
            if now-q.started>4 then return "failed","equip_timeout" end
            return
        end
        local p,item=q.pond,q.rod
        if held(a)~=item or not usable(a,item) then return "failed","rod_changed" end
        local line=item.components.fishingrod
        if not p:IsValid() or p.frozen or not p.components.fishable or p.components.fishable:IsFrozenOver()
            or E.distance(a,p)>radius or not shore(a,p) then return "failed","pond_unavailable" end
        if q.stage=="equip" then
            if not a.sg:HasStateTag("busy") then cast(a,q) end
            return
        end
        if not q.native_succeeded then
            if now-q.started>9 then return "failed","cast_timeout" end
            return
        end
        if line.target~=p or line.fisherman~=a or not a.sg:HasStateTag("fishing") then
            return "failed","fishing_interrupted"
        end
        -- REEL is an instant action. One native call hooks on nibble; the
        -- second reels in during fishing_strain, before a worn rod snaps.
        if line:HasHookedFish() or line:FishIsBiting() then
            if not G.BufferedAction(a,p,G.ACTIONS.REEL,item):Do() then return "failed","reel_failed" end
            if line:HasCaughtFish() then
                q.stage,q.fish,q.landed_at="landing",line.caughtfish,now
            end
        elseif p.components.fishable:GetFishPercent()<=0 then return "failed","pond_empty" end
    end
    return F
end
return M
