-- Verified seed/supplies chest persistence via DST native OnSave/LoadPostPass refs.
-- Never scans the world, never guesses by proximity, never claims player chests.
local M = {}

local MAX_DIST_SQ = 4.0 -- 2.0 units tolerance for restored chest position

local function valid_guid(v)
    return type(v) == "number" and v == v and v > 0 and v < 2 ^ 53 and v % 1 == 0
end

local function finite(n)
    return type(n) == "number" and n == n and math.abs(n) < math.huge
end

local function keeper_ok(actor, owner_userid)
    -- LoadPostPass runs before the controller rebinds the companion.
    return type(owner_userid) == "string" and owner_userid ~= ""
        and type(actor) == "table" and actor.IsValid and actor:IsValid()
        and (actor.prefab == "wickerbottom" or actor.prefab == "wilson")
        and (not actor.userid or actor.userid == "")
        and actor._jev_companion_id == "buddy2"
        and actor._jev_companion_created_for == owner_userid
        and (not actor._jev_companion_owner or actor._jev_companion_owner == owner_userid)
end

local function valid_chest(G, e, owner_userid)
    if type(e) ~= "table" or not e.IsValid or not e:IsValid() or not valid_guid(e.GUID) then
        return false
    end
    if G and G.Ents and G.Ents[e.GUID] ~= e then
        return false
    end
    if e.prefab ~= "treasurechest" or e.persists == false or not e.Transform or not e.HasTag then
        return false
    end
    if e:HasTag("INLIMBO") or e:HasTag("burnt") then
        return false
    end
    if not (e.components and e.components.container ~= nil) then
        return false
    end
    if e._jev_bin_owner and e._jev_bin_owner ~= owner_userid then
        return false
    end
    return true
end

local function pack_bin(e, owner_userid)
    if not valid_chest(nil, e, owner_userid) then
        return nil
    end
    local x, _, z = e.Transform:GetWorldPosition()
    if not (finite(x) and finite(z)) then
        return nil
    end
    return { guid = e.GUID, x = x, z = z }
end

local function resolve_bin(G, saved, newents, owner_userid)
    if type(saved) ~= "table" or not valid_guid(saved.guid)
        or not finite(saved.x) or not finite(saved.z) then
        return nil
    end
    local rec = newents[saved.guid]
    local e = type(rec) == "table" and rec.entity or nil
    if not valid_chest(G, e, owner_userid) then
        return nil
    end
    local x, _, z = e.Transform:GetWorldPosition()
    if not (finite(x) and finite(z)) then
        return nil
    end
    local dx, dz = x - saved.x, z - saved.z
    if dx * dx + dz * dz > MAX_DIST_SQ then
        return nil
    end
    return e
end

function M.save(actor, owner_userid)
    if not keeper_ok(actor, owner_userid) then
        return nil, nil
    end
    local seed = pack_bin(actor._jev_seed_bin, owner_userid)
    local supplies = pack_bin(actor._jev_supplies_bin, owner_userid)
    if seed and supplies and seed.guid == supplies.guid then
        supplies = nil
    end
    if not seed and not supplies then
        return nil, nil
    end
    local data = { version = 1, owner = owner_userid }
    local refs = {}
    if seed then
        data.seed_bin = seed
        refs[#refs + 1] = seed.guid
    end
    if supplies then
        data.supplies_bin = supplies
        refs[#refs + 1] = supplies.guid
    end
    return data, refs
end

function M.load(G, E, actor, owner_userid, data, newents)
    if type(data) ~= "table" or data.version ~= 1 or data.owner ~= owner_userid
        or type(newents) ~= "table" or not keeper_ok(actor, owner_userid) then
        return nil
    end
    local seed = resolve_bin(G, data.seed_bin, newents, owner_userid)
    local supplies = resolve_bin(G, data.supplies_bin, newents, owner_userid)
    if seed and supplies and seed == supplies then
        supplies = nil
    end
    local restored = {}
    if seed then
        actor._jev_seed_bin = seed
        seed._jev_bin_owner = owner_userid
        restored.seed_bin = seed
    end
    if supplies then
        actor._jev_supplies_bin = supplies
        supplies._jev_bin_owner = owner_userid
        restored.supplies_bin = supplies
    end
    if (restored.seed_bin or restored.supplies_bin) and E and E.trace then
        E.trace("bin_restored", {
            buddy_guid = actor.GUID,
            seed_bin = restored.seed_bin and restored.seed_bin.GUID or nil,
            supplies_bin = restored.supplies_bin and restored.supplies_bin.GUID or nil,
        })
    end
    return restored
end

return M
