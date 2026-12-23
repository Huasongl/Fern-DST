-- A local veto for trap work only. Never acquire a target or change movement.
local M = {}
local RANGE, INTERVAL, COOLDOWN = 24, .25, 6
local EXCLUDE = {"INLIMBO", "FX", "DECOR", "playerghost"}
local ALLIES = {chester=true, hutch=true, glommer=true, abigail=true, bernie_active=true, bernie_big=true}
local HEARTHS = {campfire=true, firepit=true, coldfire=true, coldfirepit=true}

local function finite(v)
    return type(v) == "number" and math.abs(v) < math.huge
end

local function friendly(a, e)
    return e and (e == a or ALLIES[e.prefab] or (e.HasTag and e:HasTag("player"))
        or (a._jev_companion_owner and a._jev_companion_owner ~= ""
            and e._jev_companion_owner == a._jev_companion_owner))
end

local function danger(E, a, e)
    if e == a or not e:IsValid() then return end
    local c = e.components or {}
    if e:HasTag("fire") or (c.burnable and not HEARTHS[e.prefab] and c.burnable:IsBurning()) then
        return 5
    end
    if friendly(a, e) or (c.follower and friendly(a, c.follower.leader))
        or (c.health and c.health:IsDead()) then return end
    if E.passive_shadow and E.passive_shadow(a,e) then return end
    if c.combat and friendly(a, c.combat.target) then return RANGE end
    if e:HasTag("hostile") or e:HasTag("monster") then return 8 end
end

function M.safe(G, E, a, x, z, now, team)
    if not (a and a:IsValid() and team and finite(x) and finite(z) and finite(now)) then return false end
    local ax, az = E.position(a)
    if not finite(ax) or not finite(az) then return false end
    local dx, dz = x-ax, z-az
    local length2 = dx*dx + dz*dz
    local arrived = length2 <= 4
    -- BufferedAction.validfn can run many times per frame. Never reuse the
    -- approach check after arriving, changing destination or changing actor.
    local prev = team._hound_scan
    if prev and prev.actor == a and prev.x == x and prev.z == z and prev.arrived == arrived
        and now >= prev.time and now-prev.time < INTERVAL and (ax-prev.ax)^2+(az-prev.az)^2 < 1 then
        return now >= (team.unsafe_until or 0)
    end
    team._hound_scan = {actor=a, x=x, z=z, ax=ax, az=az, arrived=arrived, time=now}
    for _, e in ipairs(G.TheSim:FindEntities(ax,0,az,RANGE,nil,EXCLUDE)) do
        local radius = danger(E, a, e)
        if radius then
            local ex, ez = E.position(e)
            local hx, hz = ex-ax, ez-az
            -- Closest point on the segment includes both the actor and site.
            local t = length2 > 0 and math.max(0, math.min(1, (hx*dx+hz*dz)/length2)) or 0
            if hx*hx+hz*hz <= RANGE*RANGE and (hx-t*dx)^2+(hz-t*dz)^2 <= radius*radius then
                team.unsafe_until = math.max(team.unsafe_until or 0, now+COOLDOWN)
                return false
            end
        end
    end
    return now >= (team.unsafe_until or 0)
end

return M
