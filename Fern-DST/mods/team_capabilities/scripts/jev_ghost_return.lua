-- Bound autonomous ghosts travel normally and use the world's own haunt action.
local M={}
function M.install(G,E)
    local portal
    local function allowed(p)
        return p and p:IsValid() and p:HasTag("multiplayer_portal")
            and p:HasTag("resurrector") and not p:IsInLimbo()
            and p.components and p.components.hauntable
    end
    local function find(a)
        if allowed(portal) then return portal end
        local best=nil
        local x,_,z=a.Transform:GetWorldPosition()
        for _,p in ipairs(G.TheSim:FindEntities(x,0,z,4096,{"multiplayer_portal","resurrector"},{"INLIMBO"})) do
            if allowed(p) and (not best or E.distance(a,p)<E.distance(a,best)) then best=p end
        end
        portal=best
        return best
    end
    function E.return_ghost(r,now)
        local a=r.buddy
        local slot=a._jev_companion_slot
        local host=r.host_return and r.is_self and a==r.player and slot and slot.host_manager
            and ((slot.id=="buddy2" and a.prefab=="wickerbottom") or (slot.id=="buddy1" and a.prefab=="wendy"))
            and E.is_host_manager and E.is_host_manager(a)
        if not host and (r.is_self or a==r.player or (a.userid and a.userid~="") or not r.portal_auto) then return false end
        if not a:HasTag("playerghost") or a._jev_companion_owner~=r.player.userid
            or not a.components.locomotor then return false end
        if now<(r.portal_next or 0) then return true end
        r.portal_next=now+1
        if a.sg and a.sg:HasStateTag("busy") then return true end
        local p=find(a)
        if not p then
            if r.portal_moving then E.stop(a);r.portal_moving=nil end
            r.portal_next=now+8
            return false
        end
        if p:HasTag("haunted") then return true end
        local d=E.distance(a,p)
        -- A distant saved ghost can stay asleep despite SetCanSleep(false).
        -- Advance only a single, speed-limited step, then retry normal travel.
        if not host and d>3.2 and a.IsAsleep and a:IsAsleep() then
            local x,_,z=a.Transform:GetWorldPosition()
            local px,_,pz=p.Transform:GetWorldPosition()
            local speed=a.components.locomotor:GetRunSpeed() or 0
            local step=math.min(1.5,speed*.25,d-3)
            if step>0 then
                a.Transform:SetPosition(x+(px-x)*step/d,0,z+(pz-z)*step/d)
                r.portal_next=now+.25
                r.portal_moving=nil;r.portal_distance=nil
            end
            return true
        end
        if d>3.2 then
            if not r.portal_distance or d<r.portal_distance-.3 then
                r.portal_distance=d;r.portal_progress=now
            elseif now-(r.portal_progress or now)>12 then
                E.stop(a);r.portal_moving=nil;r.portal_distance=nil;r.portal_next=now+10
                return true
            end
            if not r.portal_moving or not a.components.locomotor:WantsToMoveForward() or now>=(r.portal_route or 0) then
                r.portal_route=now+4
                a.components.locomotor:GoToEntity(p,nil,true)
                r.portal_moving=true
            end
            return true
        end
        if r.portal_moving then E.stop(a);r.portal_moving=nil end
        -- Respawning drops the ghost's light. In an unlit night, wait at
        -- the portal for daylight rather than spending another life there.
        local state=G.TheWorld and G.TheWorld.state
        if state and state.isnight and not state.isfullmoon
            and not (G.TheWorld.HasTag and G.TheWorld:HasTag("cave"))
            and not (E.portal_light and E.portal_light(p)) then
            r.portal_next=now+1
            return true
        end
        r.portal_next=now+5
        local act=G.BufferedAction(a,p,G.ACTIONS.HAUNT)
        a.components.locomotor:PushAction(act,true)
        return true
    end
end
return M
