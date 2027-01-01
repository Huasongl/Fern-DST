-- Local one-hit counterattack. Never changes combat stats, target brain or cooldowns.
local Duel = {}

local function is_wigfrid_active_hunt(a,t)
    if not a or a.prefab~="wathgrithr" then return false end
    local slot=a._jev_companion_slot
    local owners=slot and slot.engine and slot.engine.owners
    local r=owners and owners[a._jev_companion_owner]
    if r and not r.guard_enemy then
        -- Before dispatch assigns r.active, only the wait rule applies.
        local probe=r.active==nil
        return not probe and r.active.op=="attack" and r.active.attack_target==t,probe
    end
    return false
end

function Duel.clear(a)
    local s=a and a._jev_bird_duel
    if not s then return end
    a:RemoveEventCallback("onhitother",s.onhit)
    a:RemoveEventCallback("onmissother",s.onmiss)
    a:RemoveEventCallback("newstate",s.onwindup,s.target)
    a._jev_bird_duel=nil
    if s.started and (s.mode=="open" or s.mode=="strike") then a:ClearBufferedAction() end
    local c=a.components.combat
    if c and c.target==s.target then c:SetTarget(nil) end
end

local function armed(G,a)
    local inv=a.components.inventory
    local hand=inv and inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)
    return hand and hand.components.weapon and not hand.components.projectile
        and hand.prefab~="torch" and hand.prefab~="lantern"
end

local function clear_area(G,E,a,target,except)
    local x,z=E.position(target)
    for _,e in ipairs(G.TheSim:FindEntities(x,0,z,18,{"_combat"},{"INLIMBO","player","playerghost"})) do
        local c=e.components
        if e~=target and e~=except and not (c.health and c.health:IsDead()) and not (E.passive_shadow and E.passive_shadow(a,e))
            and (e.prefab=="tallbird"
            or e:HasTag("hostile") or e:HasTag("monster") or c.combat and c.combat.target==a) then
            return false
        end
    end
    return true
end

-- An absent parent can still be alive offscreen. Check nest ownership and
-- the surrounding area both at observation time and before queuing PICK.
function Duel.clear_nest(G,E,a,nest)
    if not a._jev_companion_owner or not G.TheWorld.state.isday
        or E.health_ratio(a)<.4 or nest.prefab~="tallbirdnest" then return false end
    local spawner=nest.components.childspawner
    if not spawner or spawner.childreninside~=0 or not spawner.childrenoutside
        or next(spawner.childrenoutside) then return false end
    return clear_area(G,E,a,nest)
end

local WENDY_WEAPONS={spear=true,hambat=true,tentaclespike=true,batbat=true,nightsword=true,glasscutter=true,ruins_bat=true,axe=true,goldenaxe=true,pickaxe=true,goldenpickaxe=true}

function Duel.fresh_bat(item)
    local c=item and item.prefab=="hambat" and item.components
    return c and c.equippable and c.perishable and c.perishable:GetPercent()>=.7 or false
end

local function armor_intact(c)
    return not c.armor or (c.armor.condition or 0)>0
end

local function usable_weapon(item)
    local c=item.components
    return c and c.weapon and (not c.finiteuses or c.finiteuses.GetUses and c.finiteuses:GetUses()>0)
        and armor_intact(c)
end

-- An occupied nest is never a safe landmark or incidental food. Offer only
-- a deliberate daylight pick with one observed parent and a clear way back.
function Duel.nest_lure(G,E,a,nest)
    if not a._jev_companion_owner or nest.prefab~="tallbirdnest" or not G.TheWorld.state.isday
        or E.health_ratio(a)<.6 or not armed(G,a) then return end
    local spawner=nest.components.childspawner
    if not spawner or spawner.childreninside~=0 or not spawner.childrenoutside then return end
    local key,bird=next(spawner.childrenoutside)
    if not bird or next(spawner.childrenoutside,key) or bird.prefab~="tallbird"
        or not bird:IsValid() or not bird.components.health or bird.components.health:IsDead()
        or not bird.components.combat or bird.components.combat.target
        or E.distance(a,bird)>18 or E.distance(nest,bird)>18 then return end
    local inv=a.components.inventory
    local hunger=a.components.hunger
    if not hunger or hunger:IsStarving() or inv:IsFull() then return end
    local weapon=inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)
    if not usable_weapon(weapon) or weapon.components.tool then return end
    local function protected(slot)
        local item=slot and inv:GetEquippedItem(slot)
        return item and item.components.armor and armor_intact(item.components)
    end
    if not (protected(G.EQUIPSLOTS.HEAD) or protected(G.EQUIPSLOTS.BODY)) then return end
    local x,z=E.position(nest)
    local ax,az=E.position(a)
    local bx,bz=E.position(bird)
    local d=E.distance(a,nest)
    if d<4 or d>12 or (ax-x)*(bx-x)+(az-z)*(bz-z)>0
        or not E.valid_point(a,ax,az,12) or not E.valid_point(a,x,z,12)
        or not E.clear_collect_path(a,{x=x,z=z}) or not clear_area(G,E,a,bird)
        or not clear_area(G,E,a,nest,bird) or not clear_area(G,E,a,a,bird) then return end
    return {guard_guid=bird.GUID,return_x=ax,return_z=az}
end

local function hunt_kit(G,inv,daylight)
    local hand=inv and inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)
    if not hand then return false end
    local spear=hand.prefab=="spear_wathgrithr" or hand.prefab=="spear_wathgrithr_lightning"
    if spear then
        -- Older inventory snapshots only supplied the spear prefab.
        if hand.components and not usable_weapon(hand) then return false end
        if daylight then return true end
    elseif not (Duel.fresh_bat(hand) or hand.prefab=="wathgrithr_shield" and usable_weapon(hand)) then
        return false
    end
    local head=inv:GetEquippedItem(G.EQUIPSLOTS.HEAD)
    if not head or (head.prefab~="wathgrithrhat" and head.prefab~="wathgrithr_improvedhat") then return false end
    local c=head.components
    return not c or c.equippable~=nil and armor_intact(c)
end

function Duel.safe(G,E,a,target,guard)
    local hunt=not guard and a.prefab=="wathgrithr" and a._jev_companion_owner and G.TheWorld.state.isday
    if G.TheWorld.state.isnight or E.health_ratio(a)<(hunt and .25 or .4) or
        (not hunt and a.components.hunger and a.components.hunger:IsStarving()) then return false end
    if a.prefab=="wathgrithr" and a._jev_companion_owner then
        local inv=a.components.inventory
        local function ready(slot,prefab)
            local worn=inv and inv:GetEquippedItem(slot)
            if worn and worn.prefab==prefab then return true end
            return guard and inv and inv:FindItem(function(i)
                return i.prefab==prefab and i.components.equippable~=nil
            end)
        end
        if guard then
            local bat=inv and Duel.fresh_bat(inv:GetEquippedItem(G.EQUIPSLOTS.HANDS))
            local spear=ready(G.EQUIPSLOTS.HANDS,"spear_wathgrithr")
            if not (bat or spear) or not ready(G.EQUIPSLOTS.HEAD,"wathgrithrhat") then return false end
        elseif not hunt_kit(G,inv,hunt) then return false end
        if not clear_area(G,E,a,target) then return false end
    elseif a.prefab=="wendy" then
        local bond=a.components.ghostlybond
        local pet=bond and bond.summoned and bond.ghost
        local pet_alive=pet and pet:IsValid() and not (pet.components.health and pet.components.health:IsDead())
        local inv=a.components.inventory
        local has_weapon=armed(G,a) or (inv and inv:FindItem(function(i)
            return WENDY_WEAPONS[i.prefab] and i.components.equippable~=nil
        end))
        if not pet_alive or not has_weapon then return false end
        if not clear_area(G,E,a,target) then return false end
    elseif not armed(G,a) then
        local inv=a.components.inventory
        if not (guard and inv and inv:FindItem(function(i) return i.prefab=="spear_wathgrithr" end)) then return false end
    end
    for _,other in ipairs(E.threats(a)) do
        if other.guid~=target.GUID then return false end
    end
    return true
end

local function retreat(E,a,t,s,now)
    if s.mode=="out" and now<s.next_move then return true end
    local x,z=E.position(a)
    local tx,tz=E.position(t)
    local dx,dz=x-tx,z-tz
    local len=math.sqrt(dx*dx+dz*dz)
    if len<.01 then dx,dz,len=1,0,1 end
    dx,dz=dx/len,dz/len
    local step=math.max(1,5.1-len)
    -- Curve the recovery leg to avoid dragging a 16-hit fight far away.
    -- During the actual wind-up use the fastest way out, straight back.
    local turn=s.spent and t.components.combat:GetCooldown()>.42 and not t.sg:HasStateTag("attack")
    local angles=turn and {.68,.45,0,-.45,-.68} or {0,.45,-.45,.85,-.85}
    -- A coast can close the entire rear arc. Turn along shore or pass the bird
    -- instead of giving up locomotion while a peck is already in flight.
    for _,v in ipairs({1.1,-1.1,1.45,-1.45,1.8,-1.8,2.15,-2.15,2.6,-2.6,math.pi}) do
        angles[#angles+1]=v
    end
    for _,angle in ipairs(angles) do
        local c,d=math.cos(angle),math.sin(angle)
        local u,v=dx*c-dz*d,dx*d+dz*c
        local stride=math.abs(angle)>1 and 5.5 or step
        local px,pz=x+u*stride,z+v*stride
        if E.valid_point(a,px,pz,7) and E.valid_point(a,x+u*stride*.5,z+v*stride*.5,7) then
            a:ClearBufferedAction()
            E.move(a,px,pz)
            s.mode="out"
            s.next_move=now+(math.abs(angle)>1 and .48 or .22)
            return true
        end
    end
    return false
end

local function can_swing(a)
    return not a.components.combat:InCooldown() and not (a.sg and a.sg:HasStateTag("busy"))
end

local function swing(G,a,t,s,mode)
    s.mode=mode
    a.components.combat:SetTarget(t)
    a.components.locomotor:PushAction(G.BufferedAction(a,t,G.ACTIONS.ATTACK),true)
end

function Duel.step(G,E,a,t,now)
    local s=a._jev_bird_duel
    if not s or s.target~=t then
        Duel.clear(a)
        s={target=t,mode="bait",next_move=0,hits=0}
        a._jev_bird_duel=s
        local function resolve(inst,data,hit)
            if inst._jev_bird_duel~=s or not data or data.target~=t then return end
            s.spent=true
            if hit and (data.damageresolved or data.damage or 0)>0 then
                s.hits=s.hits+1
                if is_wigfrid_active_hunt(inst,t) then
                    s.last_hit_at=G.GetTime()
                    if s.mode=="open" then s.open_hit=true end
                end
            end
        end
        s.onhit=function(i,d) resolve(i,d,true) end
        s.onmiss=function(i,d) resolve(i,d,false) end
        a:ListenForEvent("onhitother",s.onhit)
        a:ListenForEvent("onmissother",s.onmiss)
        -- Respond on the actual wind-up frame; a .1 s poll can miss a third of the window.
        s.onwindup=function()
            if a._jev_bird_duel==s and t.sg and t.sg:HasStateTag("attack")
                    and not E.dead(a) and E.distance(a,t)<4.5 then
                s.next_move=0
                retreat(E,a,t,s,G.GetTime())
            end
        end
        a:ListenForEvent("newstate",s.onwindup,t)
    end
    local c=t.components.combat
    local range=E.distance(a,t)
    local winding=t.sg and t.sg:HasStateTag("attack")
    local close_peck=winding and range<4.5
    local cooldown=c:GetCooldown()
    local hunt,probe=is_wigfrid_active_hunt(a,t)
    local moving=false
    if hunt then
        s.started=s.started or now
        s.last_hit_at=s.last_hit_at or now
        -- Waiting for the bird to drop another target still counts toward the timeout.
        moving=s.last_range and (
            ((s.mode=="bait" or s.mode=="open" or s.mode=="strike") and range<s.last_range-.05)
            or (s.mode=="out" and range>s.last_range+.05))
        s.last_range=range
        local dodging=close_peck and (s.mode~="out" or now<s.next_move)
        if now-(s.last_hit_at or s.started)>=18 and not moving and not dodging then
            Duel.clear(a)
            return false
        end
    end
    if s.cycle~=c.laststartattacktime then
        s.cycle=c.laststartattacktime
        s.spent=false
        s.open_hit=nil
    end
    if (hunt or probe) and c.target~=nil and c.target~=a and not close_peck then
        local pending=a.GetBufferedAction and a:GetBufferedAction()
        if s.mode=="open" or s.mode=="strike" or (pending and pending.action==G.ACTIONS.ATTACK) then
            a:ClearBufferedAction()
        end
        local combat=a.components.combat
        if combat.target==t then combat:SetTarget(nil) end
        if s.mode~="wait" or (a.sg and a.sg:HasStateTag("moving")) then
            E.stop(a);s.mode="wait"
        end
        return true
    end
    -- A committed peck is stationary. Get clear before frame 12, then
    -- allow just one strike in the remaining window. Never count a queue as a hit.
    if winding or (s.spent and cooldown>.25) or (s.mode=="strike" and cooldown<.6) then
        if range<4.5 then return retreat(E,a,t,s,now) end
        if s.mode~="wait" then E.stop(a);s.mode="wait" end
        return true
    end
    if cooldown>=.6 then
        if s.mode~="strike" and can_swing(a) then swing(G,a,t,s,"strike") end
    elseif hunt and c.target==nil then
        -- ATTACK walks into range. Leave it buffered across polls, even at zero bird cooldown.
        local approaching=s.mode=="open" and moving
        if not approaching and not s.open_hit and now>=(s.next_open or 0) and can_swing(a) then
            s.next_open=now+2
            s.spent=false
            swing(G,a,t,s,"open")
        -- StartAttack begins cooldown before the hit frame.
        elseif s.mode=="open" and (s.spent or
            (not (a.sg and a.sg:HasStateTag("attack")) and a.components.combat:InCooldown())) then
            E.stop(a);s.mode="wait"
        end
    elseif (hunt and c.target==a and range>2.7) or (range>3.6 and (c.target~=a or range>6)) then
        if now>=s.next_move then
            local x,z=E.position(t)
            if s.mode=="open" then a:ClearBufferedAction() end
            E.move(a,x,z)
            s.mode="bait";s.next_move=now+.2
        end
    elseif s.mode~="wait" then
        E.stop(a);s.mode="wait"
    end
    return true
end
return Duel
