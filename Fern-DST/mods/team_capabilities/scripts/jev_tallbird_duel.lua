-- Local one-hit counterattack. Never changes combat stats, target brain or cooldowns.
local Duel = {}

function Duel.clear(a)
    local s=a and a._jev_bird_duel
    if not s then return end
    a:RemoveEventCallback("onhitother",s.onhit)
    a:RemoveEventCallback("onmissother",s.onmiss)
    a:RemoveEventCallback("newstate",s.onwindup,s.target)
    a._jev_bird_duel=nil
    local c=a.components.combat
    if c and c.target==s.target then c:SetTarget(nil) end
end

local function armed(G,a)
    local inv=a.components.inventory
    local hand=inv and inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)
    return hand and hand.components.weapon and not hand.components.projectile
        and hand.prefab~="torch" and hand.prefab~="lantern"
end

local function clear_area(G,E,a,target)
    local x,z=E.position(target)
    for _,e in ipairs(G.TheSim:FindEntities(x,0,z,18,{"_combat"},{"INLIMBO","player","playerghost"})) do
        local c=e.components
        if e~=target and not (c.health and c.health:IsDead()) and not (E.passive_shadow and E.passive_shadow(a,e))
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
    if (a.prefab~="wathgrithr" and a.prefab~="wendy") or not a._jev_companion_owner or not G.TheWorld.state.isday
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
        local bat=inv and Duel.fresh_bat(inv:GetEquippedItem(G.EQUIPSLOTS.HANDS))
        local spear=ready(G.EQUIPSLOTS.HANDS,"spear_wathgrithr")
        if not (bat or spear) or not (hunt and spear or ready(G.EQUIPSLOTS.HEAD,"wathgrithrhat")) then return false end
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

function Duel.step(G,E,a,t,now)
    local s=a._jev_bird_duel
    if not s or s.target~=t then
        Duel.clear(a)
        s={target=t,mode="bait",next_move=0,hits=0}
        a._jev_bird_duel=s
        local function resolve(inst,data,hit)
            if inst._jev_bird_duel~=s or not data or data.target~=t then return end
            s.spent=true
            if hit and (data.damageresolved or data.damage or 0)>0 then s.hits=s.hits+1 end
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
    local cooldown=c:GetCooldown()
    if s.cycle~=c.laststartattacktime then
        s.cycle=c.laststartattacktime
        s.spent=false
    end
    -- A committed peck is stationary. Get clear before frame 12, then
    -- allow just one strike in the remaining window. Never count a queue as a hit.
    if winding or (s.spent and cooldown>.25) or (s.mode=="strike" and cooldown<.6) then
        if range<4.5 then return retreat(E,a,t,s,now) end
        if s.mode~="wait" then E.stop(a);s.mode="wait" end
        return true
    end
    if cooldown>=.6 then
        if s.mode~="strike" and not a.components.combat:InCooldown()
                and not (a.sg and a.sg:HasStateTag("busy")) then
            s.mode="strike"
            a.components.combat:SetTarget(t)
            a.components.locomotor:PushAction(G.BufferedAction(a,t,G.ACTIONS.ATTACK),true)
        end
    elseif range>3.6 and (c.target~=a or range>6) then
        if now>=s.next_move then
            local x,z=E.position(t)
            E.move(a,x,z)
            s.mode="bait";s.next_move=now+.2
        end
    elseif s.mode~="wait" then
        E.stop(a);s.mode="wait"
    end
    return true
end
return Duel
