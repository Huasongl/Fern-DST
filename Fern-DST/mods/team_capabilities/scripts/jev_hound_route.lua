-- Pure optional escape leg. The caller owns trap eligibility and path checks.
local M = {}
local RUNOUT, MAX_TRAP_DISTANCE, CAMP_RADIUS = 4, 44, 36

local function point(p)
    return type(p) == "table" and type(p.x) == "number" and type(p.z) == "number"
        and math.abs(p.x) < 100000 and math.abs(p.z) < 100000
end

local function candidate(pos, threats, trap, home, safe, dog)
    if not point(trap) or type(trap.guid) ~= "number" or trap.guid <= 0 or trap.guid % 1 ~= 0 then return end
    local dx, dz = trap.x-pos.x, trap.z-pos.z
    local dist = math.sqrt(dx*dx + dz*dz)
    if dist > MAX_TRAP_DISTANCE then return end
    local ax, az = pos.x-dog.x, pos.z-dog.z
    local passing = dist < .75 or (dist < RUNOUT and dx*ax + dz*az <= 0)
    if passing then
        -- On or just beyond the teeth, keep the same ID and run forward.
        -- Never aim back toward a trap that the hound has already passed.
        local gap = math.sqrt(ax*ax + az*az)
        if gap == 0 or math.abs(dx*az-dz*ax) > .75*gap or dx*ax+dz*az <= -gap*gap then return end
        dx, dz = dx+RUNOUT*ax/gap, dz+RUNOUT*az/gap
    end
    local leg = math.sqrt(dx*dx + dz*dz)
    if leg < .5 then return end
    local ux, uz = dx/leg, dz/leg
    local length = passing and leg or leg + RUNOUT

    -- Keep the whole leg clear of camp. If already inside, only run outward.
    local hx, hz = home.x-pos.x, home.z-pos.z
    local t = math.min(length, hx*ux + hz*uz)
    if (trap.x-home.x)^2 + (trap.z-home.z)^2 < CAMP_RADIUS^2
        or (t > 0 and (hx-t*ux)^2 + (hz-t*uz)^2 < CAMP_RADIUS^2) then return end

    local aligned = false
    for _, h in ipairs(threats) do
        local ax, az = pos.x-h.x, pos.z-h.z
        local forward = ax*ux + az*uz
        -- Every pursuer must recede from the very first step.
        if forward < 0 then return end
        local lateral = math.abs(ax*uz - az*ux)
        if h.targeting_buddy == true then
            if forward < .8 * math.sqrt(ax*ax + az*az) or forward <= 0 then return end
            -- A direct chase to the runout should pass close to the teeth.
            if lateral * RUNOUT / (forward + length) <= 1 then aligned = true end
        elseif forward + length < (h.radius or 8) + .5 then
            return
        end
    end
    if not aligned then return end

    -- Sample both halves, including the actual trap and the runout endpoint.
    local steps = math.ceil(leg * 2)
    for i=1,steps do
        local d = leg*i/steps
        if not safe(pos.x + ux*d, pos.z + uz*d) then return end
    end
    for i=1,passing and 0 or RUNOUT*2 do
        if not safe(trap.x + ux*i*.5, trap.z + uz*i*.5) then return end
    end
    return {id="hound_trap:"..tostring(trap.guid), guid=trap.guid,
            x=pos.x + length*ux, z=pos.z + length*uz}, length
end

function M.choose(pos, threats, traps, home, safe)
    if not point(pos) or not point(home) or type(threats) ~= "table"
        or type(traps) ~= "table" or type(safe) ~= "function" then return nil end
    local chased, closest
    for _, h in ipairs(threats) do
        if not point(h) or h.prefab == "firehound" or h.kind == "fire" then return nil end
        if h.targeting_buddy == true then
            if h.prefab ~= "hound" and h.prefab ~= "icehound" then return nil end
            local d = (h.x-pos.x)^2 + (h.z-pos.z)^2
            if not closest or d < closest then chased, closest = h, d end
        end
    end
    if not chased then return nil end
    local best, nearest
    for _, trap in ipairs(traps) do
        local route, d = candidate(pos, threats, trap, home, safe, chased)
        if route and (not best or d < nearest or (d == nearest and route.guid < best.guid)) then
            best, nearest = route, d
        end
    end
    return best
end

return M
