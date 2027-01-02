-- Next-generation safe action primitives for DST-Buddy (Lua 5.1).
-- Enforces authentic DST safety invariants independently on the authoritative server.
local CampMemory=require("jev_camp_memory")
local M = {}

-- A GUID is valid only for one loaded world. Persist player ownership on
-- the placed entity itself, never infer ownership from a matching position.
function M.attach_trap(item)
    local save,load=item.OnSave,item.OnLoad
    item.OnSave=function(inst,data,...)
        if inst._jev_trapper_user then data.jev_trapper_user=inst._jev_trapper_user end
        if save then return save(inst,data,...) end
    end
    item.OnLoad=function(inst,data,...)
        local uid=data and data.jev_trapper_user
        if type(uid)=="string" and uid~="" then inst._jev_trapper_user=uid end
        if load then return load(inst,data,...) end
    end
    item:ListenForEvent("onputininventory",function(inst)
        inst._jev_trapper_user=nil
        inst._jev_trapper=nil
        inst._jev_trap_time=nil
    end)
end

M.CAPABILITIES = {
    "use_inventory_item",
    "ignite_ground_item",
    "drop_item_stack",
    "deploy_structure_item",
    "check_rabbit_trap", "prepare_rabbit",
    "give_entity",
    "kite_to_landmark",
    "sleep_in_tent",
}

M.OPS = {
    use_inventory_item = true,
    ignite_ground_item = true,
    drop_item_stack = true,
    deploy_structure_item = true,
    check_rabbit_trap = true, prepare_rabbit = true,
    give_entity = true,
    kite_to_landmark = true,
    sleep_in_tent = true,
}

local WATHGRITHR_BATTLESONGS = {
    battlesong_durability = { instant = false, skill = nil },
    battlesong_healthgain = { instant = false, skill = nil },
    battlesong_sanitygain = { instant = false, skill = nil },
    battlesong_sanityaura = { instant = false, skill = nil },
    battlesong_fireresistance = { instant = false, skill = nil },
    battlesong_lunaraligned = { instant = false, skill = "wathgrithr_allegiance_lunar" },
    battlesong_shadowaligned = { instant = false, skill = "wathgrithr_allegiance_shadow" },
    battlesong_instant_taunt = { instant = true, skill = nil },
    battlesong_instant_panic = { instant = true, skill = nil },
    battlesong_instant_revive = { instant = true, skill = "wathgrithr_songs_revivewarrior" },
}

local SAFE_USE_ITEMS = {
    panflute = true,
    book_sleep = true,
    book_horticulture = true,
    book_horticulture_upgraded = true,
    book_silviculture = true,
    book_tentacles = true,
    book_birds = true,
    sewing_kit = true,
    lifeinjector = true,
    healingsalve = true,
    bandage = true,
}
for prefab in pairs(WATHGRITHR_BATTLESONGS) do SAFE_USE_ITEMS[prefab] = true end

local WICKER_BOOK_SANITY_COST = {
    book_sleep = 33,
    book_horticulture = 33,
    book_horticulture_upgraded = 33,
    book_silviculture = 33,
    book_tentacles = 50,
    book_birds = 50,
}

local HEALER_ITEMS = {
    healingsalve = true,
    bandage = true,
    lifeinjector = true,
}

local SAFE_IGNITE_PREFABS = {
    gunpowder = true,
    slurtleslime = true,
}

local IGNITE_SOURCES = {
    torch = true,
    lighter = true,
}

local SENSITIVE_CAMP_STRUCTURES = {
    firepit = true,
    coldfirepit = true,
    cookpot = true,
    portablecookpot = true,
    icebox = true, zx_granary_veggie = true, zx_granary_meat = true,
    saltbox = true,
    treasurechest = true,
    dragonflychest = true,
    researchlab = true,
    researchlab2 = true,
    researchlab3 = true,
    researchlab4 = true,
    bookstation = true,
    sisturn = true,
    tent = true,
    siestaleanhut = true,
    meatrack = true,
    birdcage = true,
    firesuppressor = true,
}

local PROTECTED_DROP_ITEMS = {
    abigail_flower = true,
}

local PORTABLE_LIGHTS = {
    torch = true,
    lighter = true,
    lantern = true,
    minerhat = true,
    molehat = true,
    yellowstaff = true,
}

local SAFE_DEPLOY_ITEMS = {
    wall_stone_item = true,
    wall_wood_item = true,
    wall_hay_item = true,
    trap = true,
    trap_teeth = true,
    dug_grass = true,
    dug_sapling = true,
    dug_berrybush = true,
    dug_berrybush2 = true,
    dug_berrybush_juicy = true,
    pinecone = true,
    acorn = true,
    twiggy_nut = true,
}

local SAFE_GIVE_TARGETS = {
    birdcage = true,
    antlion = true,
    pigman = true,
    bunnyman = true,
}

local BUNNYMAN_MEAT_ITEMS = {
    meat = true,
    smallmeat = true,
    monstermeat = true,
    cookedmeat = true,
    cookedsmallmeat = true,
    cookedmonstermeat = true,
    meat_dried = true,
    smallmeat_dried = true,
    monstermeat_dried = true,
    jerky = true,
    drumstick = true,
    drumstick_cooked = true,
    froglegs = true,
    froglegs_cooked = true,
    bird_egg = true,
    bird_egg_cooked = true,
    tallbirdegg = true,
    tallbirdegg_cooked = true,
    hambat = true,
    meatballs = true,
    bonestew = true,
    baconeggs = true,
    perogies = true,
    pierogi = true,
    honeyham = true,
    honeynuggets = true,
    turkeydinner = true,
    fish = true,
    fish_cooked = true,
    pondfish = true,
    pondfish_cooked = true,
    fishmeat = true,
    fishmeat_cooked = true,
    fishmeat_small = true,
    fishmeat_small_cooked = true,
    eel = true,
    eel_cooked = true,
    batwing = true,
    batwing_cooked = true,
    barnacle = true,
    barnacle_cooked = true,
    fishsticks = true,
    fishtacos = true,
    surfnturf = true,
    kabobs = true,
    unagi = true,
    monsterlasagna = true,
    frogglebunwich = true,
    plantmeat = true,
    plantmeat_cooked = true,
    leafymeat = true,
    leafymeat_cooked = true,
    trunk_summer = true,
    trunk_winter = true,
    trunk_cooked = true,
    spoiled_fish = true,
    spoiled_fish_small = true,
    wobster_sheller_land = true,
    wobster_moonglass_land = true,
}

local VALID_KITE_LANDMARKS = {
    forest = true,
    hound_arena = true,
    pond = true,
    lava_arena = true,
}

local SAFE_SLEEP_STRUCTURES = {
    tent = true,
    siestahut = true,
}

local function finite(v)
    return type(v) == "number" and v == v and math.abs(v) < 1e7
end

local function valid_guid(v)
    return type(v) == "number" and v == v and v >= 1 and v <= 9007199254740991 and v % 1 == 0
end

local function valid_prefab(v)
    return type(v) == "string" and #v >= 1 and #v <= 64 and v:match("^[a-z0-9_]+$") ~= nil
end

local function dist2d(x1, z1, x2, z2)
    return math.sqrt((x1 - x2) ^ 2 + (z1 - z2) ^ 2)
end

local function round2(v)
    return math.floor(v * 100 + 0.5) / 100
end

local function stack_size(item)
    return item and item.components and item.components.stackable and item.components.stackable:StackSize() or 1
end

local function is_busy(a)
    return a.sg and a.sg.HasStateTag and (a.sg:HasStateTag("busy") or a.sg:HasStateTag("nointerrupt")) or false
end

local function item_usable(item)
    if not item or not item:IsValid() then return false end
    local c = item.components or {}
    if c.fueled and c.fueled.GetPercent and c.fueled:GetPercent() <= 0 then return false end
    if c.finiteuses and c.finiteuses.GetUses and c.finiteuses:GetUses() <= 0 then return false end
    if c.finiteuses and c.finiteuses.GetPercent and c.finiteuses:GetPercent() <= 0 then return false end
    if c.perishable and c.perishable.IsSpoiled and c.perishable:IsSpoiled() then return false end
    return true
end

local function transferable(item)
    local c = item and item.components or {}
    return item and item:IsValid() and c.inventoryitem and not c.inventoryitem.islockedinslot
        and not c.container and not c.itemmimic and not item:HasTag("heavy")
end

local function get_stores(inv)
    local result = {}
    if not inv then return result end
    result[1] = inv
    local ov = inv.GetOverflowContainer and inv:GetOverflowContainer()
    if ov then result[#result + 1] = ov end
    return result
end

local function store_rows(store)
    return store.itemslots or store.slots or {}
end

local function find_carried_entries(a, pred)
    local inv = a and a.components and a.components.inventory
    local out, seen = {}, {}
    if not inv then return out end
    for _, store in ipairs(get_stores(inv)) do
        local rows = store_rows(store)
        local max_slots = store.maxslots or store.numslots or 0
        if max_slots > 0 then
            for slot = 1, max_slots do
                local item = rows[slot]
                if item and item:IsValid() and not seen[item] and (not pred or pred(item)) then
                    seen[item] = true
                    out[#out + 1] = { store = store, item = item, slot = slot }
                end
            end
        else
            for slot, item in pairs(rows) do
                if item and item:IsValid() and not seen[item] and (not pred or pred(item)) then
                    seen[item] = true
                    out[#out + 1] = { store = store, item = item, slot = slot }
                end
            end
        end
    end
    if inv.FindItems then
        for _, item in ipairs(inv:FindItems(function(i) return i and i:IsValid() end) or {}) do
            local equipped = inv.IsItemEquipped and inv:IsItemEquipped(item) or false
            if not equipped and not seen[item] and (not pred or pred(item)) then
                seen[item] = true
                out[#out + 1] = { store = inv, item = item, slot = nil }
            end
        end
    end
    return out
end

local function find_all_items(a, pred)
    local inv = a and a.components and a.components.inventory
    local out, seen = {}, {}
    if not inv then return out end
    for _, entry in ipairs(find_carried_entries(a, pred)) do
        seen[entry.item] = true
        out[#out + 1] = entry.item
    end
    for _, item in pairs(inv.equipslots or {}) do
        if item and item:IsValid() and not seen[item] and (not pred or pred(item)) then
            seen[item] = true
            out[#out + 1] = item
        end
    end
    local active = inv.activeitem
    if active and active:IsValid() and not seen[active] and (not pred or pred(active)) then
        seen[active] = true
        out[#out + 1] = active
    end
    return out
end

local function inventory_count(a, prefab)
    local total = 0
    for _, item in ipairs(find_all_items(a, function(i) return i.prefab == prefab end)) do
        total = total + stack_size(item)
    end
    return total
end

local function is_sensitive_structure(e)
    if not e or not e:IsValid() or type(e.prefab) ~= "string" then return false end
    if SENSITIVE_CAMP_STRUCTURES[e.prefab] then return true end
    if e.prefab:sub(1, 11) == "researchlab" then return true end
    return false
end

local function active_song_names(si)
    local names = {}
    for _, song in ipairs(si.active_songs or {}) do
        local prefab = song.ITEM_NAME
        if not WATHGRITHR_BATTLESONGS[prefab] and type(song.NAME) == "string" then
            local name = string.lower(song.NAME)
            prefab = WATHGRITHR_BATTLESONGS[name] and name or "battlesong_" .. name
        end
        if WATHGRITHR_BATTLESONGS[prefab] then names[#names + 1] = prefab end
    end
    return names
end

-- Observation, admission and execution all consult the current native components.
local function song_blocker(a, prefab, item)
    if a.prefab ~= "wathgrithr" then return "wathgrithr_only" end
    local si = a.components and a.components.singinginspiration
    if not si then return "singing_unavailable" end
    if not item then return "item_not_carried" end
    if not (item.components and item.components.singable and item.songdata) then
        return "song_component_missing"
    end
    local req = item.songdata.REQUIRE_SKILL or WATHGRITHR_BATTLESONGS[prefab].skill
    local tree = a.components.skilltreeupdater
    if req and not (tree and tree.IsActivated and tree:IsActivated(req)) then
        return "skill_required"
    end
    if not item.songdata.INSTANT and si.IsSongActive and si:IsSongActive(item.songdata) then
        return "song_already_active"
    end
    if item.songdata.INSTANT and item.components.rechargeable and not item.components.rechargeable:IsCharged() then
        return "song_on_cooldown"
    end
    if si.CanAddSong and not si:CanAddSong(item.songdata, item) then
        if item.songdata.INSTANT or (si.available_slots or 0) <= 0 then return "inspiration_too_low" end
        return "song_slots_full"
    end
end

function M.wathgrithr_stage(a)
    if not (a and a:IsValid() and a.prefab == "wathgrithr") then return nil end
    local si = a.components and a.components.singinginspiration
    if not si then return nil end
    local stage = {
        inspiration = round2(si.current or 0), inspiration_max = round2(si.max or 100),
        available_slots = si.available_slots or 0, active_songs = active_song_names(si),
        carried_songs = {}, singable_now = {},
    }
    for _, entry in ipairs(find_carried_entries(a, function(i)
        return WATHGRITHR_BATTLESONGS[i.prefab] and item_usable(i)
    end)) do
        local item = entry.item
        local prefab = item.prefab
        local instant = WATHGRITHR_BATTLESONGS[prefab].instant
        local recharge = instant and item.components and item.components.rechargeable
        local reason = song_blocker(a, prefab, item)
        local active = not instant and item.songdata and si.IsSongActive and si:IsSongActive(item.songdata) or false
        stage.carried_songs[#stage.carried_songs + 1] = {
            prefab = prefab, instant = instant, active = active, can_sing = reason == nil,
            cooldown_ready = not recharge or recharge:IsCharged(), reason = reason or "",
        }
        if not reason and not active then stage.singable_now[#stage.singable_now + 1] = prefab end
    end
    return stage
end

function M.new(G, E, Storage)
    local P = {}
    P.OPS = M.OPS
    P.CAPABILITIES = M.CAPABILITIES
    P.wathgrithr_stage = M.wathgrithr_stage

    function P.library(a)
        local out={books={},fresh_caps={}}
        local reader=a.components.reader
        local san=a.components.sanity
        for _,entry in ipairs(find_carried_entries(a,item_usable)) do
            local item=entry.item
            local key,c=item.prefab,item.components
            if (key=="green_cap" or key=="blue_cap") and c.perishable and c.perishable:IsFresh() then
                out.fresh_caps[key]=(out.fresh_caps[key] or 0)+(c.stackable and c.stackable:StackSize() or 1)
            elseif (key=="book_horticulture" or key=="book_horticulture_upgraded") and c.book then
                local cost=WICKER_BOOK_SANITY_COST[key]
                local allowed=san and san.max>0 and (san.current-cost)/san.max>0.25
                out.books[#out.books+1]={prefab=key,uses=c.finiteuses and c.finiteuses:GetUses(),
                    cost=cost,above_floor=allowed or false,reader=reader and reader.Read~=nil or false}
            end
        end
        if #out.books>0 then out.garden=require("jev_seed_breeding").garden(G,E,a) end
        return out
    end

    function P.can_handle(op)
        return M.OPS[op] == true
    end

    local function resolve_camp_anchor(a, q, r)
        local args = q and q.args or {}
        if finite(args.camp_x) and finite(args.camp_z) then
            return args.camp_x, args.camp_z
        end
        if type(args.camp_anchor) == "table" and finite(args.camp_anchor.x) and finite(args.camp_anchor.z) then
            return args.camp_anchor.x, args.camp_anchor.z
        end
        if r and type(r.home) == "table" and finite(r.home.x) and finite(r.home.z) then
            return r.home.x, r.home.z
        end
        if a and type(a._jev_companion_home) == "table"
            and finite(a._jev_companion_home.x) and finite(a._jev_companion_home.z) then
            return a._jev_companion_home.x, a._jev_companion_home.z
        end
        local places = a and a._jev_companion_places
        local home = places and places.home
        if home then
            if home.anchor_id and E.place_target then
                local ent = E.place_target(a, home.anchor_id)
                if ent and ent:IsValid() then
                    return E.position(ent)
                end
            end
            local row = places.rows and home.anchor_id and places.rows[home.anchor_id]
            if row and finite(row.x) and finite(row.z) then
                return row.x, row.z
            end
            if finite(home.x) and finite(home.z) then
                return home.x, home.z
            end
        end
        return nil, nil
    end

    local function find_ignition_source(a)
        local inv = a and a.components and a.components.inventory
        if not inv then return nil end
        if inv.GetEquippedItem and G.EQUIPSLOTS and G.EQUIPSLOTS.HANDS then
            local held = inv:GetEquippedItem(G.EQUIPSLOTS.HANDS)
            if held and IGNITE_SOURCES[held.prefab] and item_usable(held) then
                return held
            end
        end
        for _, item in ipairs(find_all_items(a, function(i)
            return IGNITE_SOURCES[i.prefab] and item_usable(i)
        end)) do
            return item
        end
        return nil
    end

    local function is_valid_ground_explosive(e, expected_prefab)
        if not e or not e:IsValid() or e:HasTag("INLIMBO") or e:HasTag("fire") then return false end
        if not SAFE_IGNITE_PREFABS[e.prefab] then return false end
        if expected_prefab and e.prefab ~= expected_prefab then return false end
        local c = e.components or {}
        if c.inventoryitem and c.inventoryitem.owner ~= nil then return false end
        if c.burnable and c.burnable.IsBurning and c.burnable:IsBurning() then return false end
        return true
    end

    local function find_ignite_target(a, args)
        local prefab = args.prefab
        if args.target_guid ~= nil then
            if not valid_guid(args.target_guid) then return nil, "invalid_target_guid" end
            local e = G.Ents and G.Ents[args.target_guid]
            if e and e:IsValid() and not SAFE_IGNITE_PREFABS[e.prefab] then
                return nil, "unsafe_ignite_prefab"
            end
            if not is_valid_ground_explosive(e, prefab) or E.distance(a, e) > 16 then
                return nil, "ignite_target_unavailable"
            end
            return e
        end
        local ax, az = E.position(a)
        local best, best_d
        for _, e in ipairs(G.TheSim:FindEntities(ax, 0, az, 16, nil, { "INLIMBO", "FX", "DECOR" })) do
            if is_valid_ground_explosive(e, prefab) then
                local d = E.distance(a, e)
                if not best_d or d < best_d then
                    best, best_d = e, d
                end
            end
        end
        if not best then return nil, "ignite_target_unavailable" end
        return best
    end

    local function has_nearby_sensitive_structure(a, target, tx, tz)
        for _, e in ipairs(G.TheSim:FindEntities(tx, 0, tz, 6.5, nil, { "INLIMBO", "FX", "DECOR" })) do
            if e ~= a and e ~= target and is_sensitive_structure(e) then
                local ex, ez = E.position(e)
                if dist2d(tx, tz, ex, ez) <= 6.0 then
                    return true, e.prefab
                end
            end
        end
        return false
    end

    local function choose_retreat_point(a, tx, tz)
        local ax, az = E.position(a)
        local base = math.atan2(az - tz, ax - tx)
        local offsets = { 0, math.pi / 6, -math.pi / 6, math.pi / 3, -math.pi / 3, math.pi / 2, -math.pi / 2, math.pi }
        for _, dist in ipairs({ 7.5, 8.5, 7.0, 9.5 }) do
            for _, off in ipairs(offsets) do
                local rx = tx + math.cos(base + off) * dist
                local rz = tz + math.sin(base + off) * dist
                if E.valid_point(a, rx, rz, 14) then
                    local safe = true
                    for _, e in ipairs(G.TheSim:FindEntities(rx, 0, rz, 4.5, nil, { "INLIMBO", "FX", "DECOR" })) do
                        if e ~= a and e:IsValid() and (e:HasTag("fire")
                            or ((e.components or {}).burnable and e.components.burnable:IsBurning())) then
                            safe = false
                            break
                        end
                    end
                    if safe then
                        return { x = rx, z = rz }
                    end
                end
            end
        end
        return nil
    end

    local function find_sew_target(a, kit, target_guid)
        local best, best_pct
        local function eval_candidate(cand)
            if not cand or not cand:IsValid() or cand == kit or cand.prefab == "sewing_kit" then return end
            local c = cand.components or {}
            local pct
            if c.fueled and c.fueled.GetPercent then
                local needs = cand:HasTag("needssewing")
                    or (G.FUELTYPE and c.fueled.fueltype == G.FUELTYPE.USAGE)
                    or (not G.FUELTYPE)
                local p = c.fueled:GetPercent()
                if needs and type(p) == "number" and p < 0.999 then
                    pct = p
                end
            elseif c.finiteuses and c.finiteuses.GetPercent and cand:HasTag("needssewing") then
                local p = c.finiteuses:GetPercent()
                if type(p) == "number" and p < 0.999 then
                    pct = p
                end
            end
            if pct ~= nil and (best_pct == nil or pct < best_pct) then
                best, best_pct = cand, pct
            end
        end
        local items = find_all_items(a)
        if valid_guid(target_guid) then
            for _, cand in ipairs(items) do
                if cand.GUID == target_guid then
                    eval_candidate(cand)
                    if best then return best end
                end
            end
        end
        for _, cand in ipairs(items) do
            eval_candidate(cand)
        end
        return best
    end

    local function has_bunnyman_forbidden_meat(a, extra_prefab)
        if extra_prefab and BUNNYMAN_MEAT_ITEMS[extra_prefab] then
            return true
        end
        for _, item in ipairs(find_all_items(a)) do
            if BUNNYMAN_MEAT_ITEMS[item.prefab] then
                return true
            end
            if item.HasTag and item:HasTag("meat") then
                return true
            end
            local edible = item.components and item.components.edible
            if edible and G.FOODTYPE and edible.foodtype == G.FOODTYPE.MEAT then
                return true
            end
        end
        return false
    end

    local function is_valid_give_target(a, e, expected_prefab)
        if not e or not e:IsValid() or e == a or e:HasTag("INLIMBO") or e:HasTag("burnt") then
            return false
        end
        if not SAFE_GIVE_TARGETS[e.prefab] or e.prefab ~= expected_prefab then
            return false
        end
        local c = e.components or {}
        if c.health and c.health.IsDead and c.health:IsDead() then return false end
        if c.burnable and c.burnable.IsBurning and c.burnable:IsBurning() then return false end
        if not c.trader then return false end
        if E.distance(a, e) > 20 then return false end
        return true
    end

    local function find_give_target(a, args)
        local tp = args.target_prefab
        if args.target_guid ~= nil then
            if not valid_guid(args.target_guid) then return nil, "invalid_target_guid" end
            local e = G.Ents and G.Ents[args.target_guid]
            if e and e:IsValid() and not SAFE_GIVE_TARGETS[e.prefab] then
                return nil, "unsafe_give_target"
            end
            if not is_valid_give_target(a, e, tp) then
                return nil, "give_target_unavailable"
            end
            return e
        end
        local ax, az = E.position(a)
        local best, best_d
        for _, e in ipairs(G.TheSim:FindEntities(ax, 0, az, 20, nil, { "INLIMBO", "FX", "DECOR" })) do
            if is_valid_give_target(a, e, tp) then
                local d = E.distance(a, e)
                if not best_d or d < best_d then
                    best, best_d = e, d
                end
            end
        end
        if not best then return nil, "give_target_unavailable" end
        return best
    end

    local function find_give_item(a, target_prefab, item_prefab)
        local entries = find_carried_entries(a, function(i)
            return i.prefab == item_prefab and transferable(i)
        end)
        if #entries == 0 then
            return nil, "item_not_carried"
        end
        if target_prefab == "antlion" and item_prefab == "heatrock" then
            local coldest, coldest_temp
            for _, entry in ipairs(entries) do
                local tcomp = entry.item.components and entry.item.components.temperature
                local temp = tcomp and tcomp.GetCurrent and tcomp:GetCurrent() or nil
                if type(temp) == "number" and temp <= 5.0 then
                    if coldest_temp == nil or temp < coldest_temp then
                        coldest, coldest_temp = entry.item, temp
                    end
                end
            end
            if not coldest then
                return nil, "heatrock_not_chilled"
            end
            return coldest
        end
        return entries[1].item
    end

    local function count_usable_portable_lights(a)
        local total = 0
        for _, item in ipairs(find_all_items(a, function(i)
            return PORTABLE_LIGHTS[i.prefab] and item_usable(i)
        end)) do
            total = total + stack_size(item)
        end
        return total
    end

    local function validate_drop_night_safety(a, prefab, count, whole_stack)
        local wstate = G.TheWorld and G.TheWorld.state or {}
        if not (wstate.isnight == true and wstate.isfullmoon ~= true) then
            return true
        end
        if not PORTABLE_LIGHTS[prefab] then
            return true
        end
        local total_lights = count_usable_portable_lights(a)
        local entries = find_carried_entries(a, function(i)
            return i.prefab == prefab and transferable(i)
        end)
        local drop_usable = 0
        if whole_stack then
            if entries[1] and item_usable(entries[1].item) then
                drop_usable = stack_size(entries[1].item)
            end
        else
            local remaining = count
            for _, entry in ipairs(entries) do
                if remaining <= 0 then break end
                local take = math.min(remaining, stack_size(entry.item))
                if item_usable(entry.item) then
                    drop_usable = drop_usable + take
                end
                remaining = remaining - take
            end
        end
        if total_lights - drop_usable <= 0 then
            return false, "last_night_light"
        end
        return true
    end

    -- -----------------------------------------------------------------------
    -- Start handlers (authoritative pre-checks before entering running state)
    -- -----------------------------------------------------------------------

    local function start_use_inventory_item(a, q, r)
        local args = q.args or {}
        local prefab = args.prefab
        if not valid_prefab(prefab) then return false, "invalid_prefab" end
        if not SAFE_USE_ITEMS[prefab] then return false, "not_in_use_whitelist" end

        local entries = find_carried_entries(a, function(i)
            return i.prefab == prefab and item_usable(i)
        end)
        if #entries == 0 and not WATHGRITHR_BATTLESONGS[prefab] then
            -- Also allow usable equipped item if applicable (rare, e.g. held panflute)
            local any_items = find_all_items(a, function(i)
                return i.prefab == prefab and item_usable(i)
            end)
            if #any_items == 0 then
                return false, "item_not_carried"
            end
        end

        local cost = WICKER_BOOK_SANITY_COST[prefab]
        if cost then
            if a.prefab ~= "wickerbottom" then
                return false, "wickerbottom_only"
            end
            local san = a.components and a.components.sanity
            local cur_san = san and san.current or 0
            local max_san = san and san.max or 250
            if max_san <= 0 or ((cur_san - cost) / max_san) <= 0.25 then
                return false, "book_sanity_too_low"
            end
            if prefab == "book_tentacles" then
                local cx, cz = resolve_camp_anchor(a, q, r)
                if cx and cz then
                    local ax, az = E.position(a)
                    if dist2d(ax, az, cx, cz) < 40.0 then
                        return false, "book_tentacles_too_close_to_camp"
                    end
                end
            end
        elseif WATHGRITHR_BATTLESONGS[prefab] then
            local reason = song_blocker(a, prefab, entries[1] and entries[1].item)
            if reason then return false, reason end
        elseif prefab == "sewing_kit" then
            local kit = entries[1] and entries[1].item or find_all_items(a, function(i)
                return i.prefab == "sewing_kit" and item_usable(i)
            end)[1]
            if not kit or not (kit.components and kit.components.sewing) then
                return false, "item_not_carried"
            end
            local target = find_sew_target(a, kit, args.target_guid)
            if not target then
                return false, "no_sewable_target"
            end
        end

        q.ng_prefab = prefab
        return true
    end

    local function start_ignite_ground_item(a, q, r)
        local args = q.args or {}
        local prefab = args.prefab
        if not valid_prefab(prefab) then return false, "invalid_prefab" end
        if not SAFE_IGNITE_PREFABS[prefab] then return false, "unsafe_ignite_prefab" end

        local source = find_ignition_source(a)
        if not source then return false, "no_ignition_source" end

        local target, reason = find_ignite_target(a, args)
        if not target then return false, reason end

        local tx, tz = E.position(target)
        local cx, cz = resolve_camp_anchor(a, q, r)
        if cx and cz and dist2d(tx, tz, cx, cz) < 36.0 then
            return false, "too_close_to_camp"
        end
        if has_nearby_sensitive_structure(a, target, tx, tz) then
            return false, "too_close_to_structure"
        end

        q.ng_ignite_target = target
        q.ng_ignite_guid = target.GUID
        q.ng_ignite_prefab = target.prefab
        q.ng_ignite_phase = "approach"
        q.ng_next_move = 0
        return true
    end

    local function start_drop_item_stack(a, q, r)
        local args = q.args or {}
        local prefab = args.prefab
        if not valid_prefab(prefab) then return false, "invalid_prefab" end
        if PROTECTED_DROP_ITEMS[prefab] then return false, "protected_item" end

        local whole_stack = args.whole_stack == true
        local count = args.count
        if args.whole_stack ~= nil and type(args.whole_stack) ~= "boolean" then
            return false, "invalid_whole_stack"
        end
        if count ~= nil then
            if not finite(count) or count % 1 ~= 0 or count < 1 or count > 40 then
                return false, "invalid_drop_count"
            end
        elseif not whole_stack then
            return false, "invalid_drop_count"
        end

        local entries = find_carried_entries(a, function(i)
            return i.prefab == prefab and transferable(i)
        end)
        if #entries == 0 then
            return false, "item_not_carried"
        end

        local ok_night, night_reason = validate_drop_night_safety(a, prefab, count or 1, whole_stack)
        if not ok_night then return false, night_reason end

        local x, z = E.position(a)
        if not E.valid_point(a, x, z, 0) then
            return false, "unsafe_drop_position"
        end

        q.ng_drop_prefab = prefab
        q.ng_drop_count = count
        q.ng_drop_whole = whole_stack
        return true
    end

    -- Grass traps are set by the vanilla ondropped event, not Deployable.
    local function open_hole(e)
        if e.prefab~="rabbithole" or not e:IsValid() then return false end
        -- The native spawner starts its world-adjusted timer on "ontrapped",
        -- before the trap is collected. A live rabbit outside still belongs to its hole.
        local sp=e.components and e.components.spawner
        if sp and sp.IsSpawnPending and sp:IsSpawnPending() and not sp.child then return false end
        return not e.springmode
            and not (e.iscollapsed and e.iscollapsed:value()) and not e:HasTag("fire")
            and not G.TheWorld.state.isspring
    end

    local function occupied(x,z)
        for _,item in ipairs(G.TheSim:FindEntities(x,0,z,2,nil,{"INLIMBO","FX","DECOR"})) do
            if item.prefab=="trap" or item.prefab=="trap_teeth" or item:HasTag("fire") then return true end
        end
        return false
    end

    function P.rabbit_holes(a,entities)
        local holes={}
        for _,e in ipairs(entities) do
            if open_hole(e) then
                local x,z=E.position(e)
                if E.valid_point(a,x,z,15) and not occupied(x,z) and E.clear_collect_path(a,{x=x,z=z}) then
                    holes[#holes+1]={guid=e.GUID,x=round2(x),z=round2(z),distance=round2(E.distance(a,e))}
                end
                if #holes>=8 then break end
            end
        end
        return holes
    end

    local function trap_entry(a)
        return find_carried_entries(a,function(item)
            return item.prefab=="trap" and item.components.trap and item_usable(item)
        end)[1]
    end

    local function start_rabbit_trap(a,q,r)
        local x,z=q.args.x,q.args.z
        if not E.valid_point(a,x,z,15) or not trap_entry(a) then return false,"trap_not_ready" end
        local around=G.TheSim:FindEntities(x,0,z,.4,nil,{"INLIMBO","FX","DECOR"})
        local hole=P.rabbit_holes(a,around)[1]
        if hole then
            q.rabbit_hole=hole
            return true
        end
        return false,"rabbit_hole_unavailable"
    end

    local function step_rabbit_trap(a,q,r)
        local hole=q.rabbit_hole
        local e=G.Ents[hole.guid]
        if not e or not open_hole(e) or occupied(hole.x,hole.z) or r.escape or #E.threats(a,r)>0
                or not E.valid_point(a,hole.x,hole.z,15) or not E.clear_collect_path(a,hole) then
            return "failed","rabbit_hole_unavailable"
        end
        if is_busy(a) then return end
        if E.distance(a,e)>1.4 then
            if E.now()>=(q.ng_next_move or 0) then
                q.ng_next_move=E.now()+.8
                E.move(a,hole.x,hole.z)
            end
            return
        end
        local entry=trap_entry(a)
        if not entry then return "failed","trap_not_carried" end
        E.stop(a)
        local item=a.components.inventory:DropItem(entry.item,false,false,G.Vector3(hole.x,0,hole.z),true)
        if not item or not item:IsValid() or not item.components.trap or not item.components.trap.isset
                or E.distance(item,e)>1.5 then return "failed","trap_not_set" end
        item._jev_trapper_user=type(a.userid)=="string" and a.userid~="" and a.userid or nil
        item._jev_trapper=a.GUID
        item._jev_trap_time=E.now()
        return "completed","rabbit_trap_set",{prefab="trap",x=hole.x,z=hole.z,guid=item.GUID}
    end

    local function own_trap(a,item)
        if not item or item.prefab~="trap" or not a.GUID
                or (item._jev_trapper_user and item._jev_trapper_user~=a.userid)
                or (not item._jev_trapper_user and item._jev_trapper~=a.GUID)
                or not item:IsValid() or item:HasTag("INLIMBO") or item:HasTag("fire") then return end
        local trap=item.components.trap
        if trap and (trap.isset or trap:IsSprung()) then return trap end
    end

    function P.rabbit_traps(a,entities)
        local traps={}
        for _,item in ipairs(entities) do
            local trap=own_trap(a,item)
            if trap and E.distance(a,item)<=15 then
                local x,z=E.position(item)
                traps[#traps+1]={guid=item.GUID,x=round2(x),z=round2(z),
                    ready=trap:IsSprung() and trap:HasLoot(),since=item._jev_trap_time}
            end
        end
        return traps
    end

    -- Use the same actor/leader and nightmare checks as the native rabbit loot table.
    -- The native action consumes whole stacks, so only accept a single carried rabbit.
    local function held_rabbit(a,guid)
        local entries=find_carried_entries(a,function(i)
            return i.prefab=="rabbit" and (not guid or i.GUID==guid)
        end)
        for _,entry in ipairs(entries) do
            local i=entry.item
            local c=i.components
            if stack_size(i)==1 and not i._fixedloot and not i:HasTag("player")
                    and c.health and not c.health:IsDead() and c.inventoryitem
                    and not c.inventoryitem.islockedinslot and c.inventoryitem:GetGrandOwner()==a and c.lootdropper
                    and c.timer and not c.timer:TimerExists("forcenightmare")
                    and c.cookable and type(c.cookable.product)=="function" then
                local leader=a.components.follower and a.components.follower:GetLeader() or a
                local product=c.cookable.product
                local ready=product(i,nil,a)=="cookedsmallmeat"
                    and (leader==a or product(i,nil,leader)=="cookedsmallmeat")
                return i,ready
            end
        end
    end

    function P.rabbit_meal(a)
        local item,ready=held_rabbit(a)
        if item then return {guid=item.GUID,ready=ready} end
    end

    local function meal_target(a,q,r)
        if r.is_self or r.player==a or r.buddy~=a or r.lease_expired or r.escape
                or not q.args.target_guid or #E.threats(a,r)>0 then return end
        if G.TheWorld.state.isnight and not (a.LightWatcher and a.LightWatcher:IsInLight()) then return end
        local item,ready=held_rabbit(a,q.args.target_guid)
        if ready then return item end
    end

    local function smallmeat_count(a)
        local count=0
        for _,entry in ipairs(find_carried_entries(a,function(i) return i.prefab=="smallmeat" end)) do
            count=count+stack_size(entry.item)
        end
        return count
    end

    local function step_prepare_rabbit(a,q,r)
        if q.rabbit_done then
            if not q.rabbit_item:IsValid() and smallmeat_count(a)>q.rabbit_before then
                return "completed","rabbit_prepared",{target_guid=q.args.target_guid,prefab="smallmeat"}
            end
            return "failed","rabbit_meat_unconfirmed"
        end
        if q.rabbit_failed then return "failed","rabbit_action_failed" end
        if q.rabbit_item or is_busy(a) then return end
        local item=meal_target(a,q,r)
        if not item then return "failed","rabbit_unavailable" end
        E.stop(a)
        local act=G.BufferedAction(a,nil,G.ACTIONS.MURDER,item)
        act.validfn=function() return meal_target(a,q,r)==item end
        act:AddSuccessAction(function() q.rabbit_done=true end)
        act:AddFailAction(function() q.rabbit_failed=true end)
        q.rabbit_before=smallmeat_count(a)
        q.rabbit_item=item
        a.components.locomotor:PushAction(act,true)
    end

    local function step_check_trap(a,q,r)
        if q.checked then return "completed","rabbit_trap_checked" end
        if q.check_failed then return "failed","trap_check_failed" end
        if q.check_sent then return end
        local item=G.Ents[q.args.target_guid]
        local trap=own_trap(a,item)
        if not trap or not trap:IsSprung() or not trap:HasLoot() or r.escape
                or G.TheWorld.state.isnight or #E.threats(a,r)>0 then
            return "failed","trap_unavailable"
        end
        local x,z=E.position(item)
        if not E.valid_point(a,x,z,15) or not E.clear_collect_path(a,{x=x,z=z})
                or a.components.inventory:IsFull() then return "failed","trap_not_reachable" end
        if is_busy(a) then return end
        if E.distance(a,item)>1.4 then
            if E.now()>=(q.ng_next_move or 0) then
                q.ng_next_move=E.now()+.8
                E.move(a,x,z)
            end
            return
        end
        E.stop(a)
        local act=G.BufferedAction(a,item,G.ACTIONS.CHECKTRAP)
        act:AddSuccessAction(function()
            q.checked=true
            if item:IsValid() then item._jev_trap_time=E.now() end
        end)
        act:AddFailAction(function() q.check_failed=true end)
        q.check_sent=true
        a.components.locomotor:PushAction(act,true)
    end

    local function start_deploy_structure_item(a, q, r)
        local args = q.args or {}
        local prefab = args.prefab
        if not valid_prefab(prefab) then return false, "invalid_prefab" end
        if not SAFE_DEPLOY_ITEMS[prefab] then return false, "unsafe_deploy_item" end
        if not finite(args.x) or not finite(args.z) then return false, "invalid_coordinates" end

        if prefab == "trap" then return start_rabbit_trap(a,q,r) end
        if prefab == "trap_teeth" then
            local cx, cz = resolve_camp_anchor(a, q, r)
            if cx and cz and dist2d(args.x, args.z, cx, cz) < 18.0 then
                return false, "trap_too_close_to_camp"
            end
        end

        local entries = find_carried_entries(a, function(i)
            return i.prefab == prefab and i.components and i.components.deployable ~= nil
        end)
        if #entries == 0 then return false, "deployable_not_carried" end

        if not E.valid_point(a, args.x, args.z, 28) then
            return false, "invalid_deploy_point"
        end

        local pt = G.Vector3(args.x, 0, args.z)
        local can_ok, can_reason = entries[1].item.components.deployable:CanDeploy(pt, nil, a)
        if not can_ok then
            return false, (type(can_reason) == "string" and can_reason ~= "") and can_reason or "cannot_deploy"
        end

        q.ng_deploy_prefab = prefab
        q.ng_deploy_x = args.x
        q.ng_deploy_z = args.z
        q.ng_next_move = 0
        return true
    end

    local function start_give_entity(a, q, r)
        local args = q.args or {}
        local target_prefab = args.target_prefab
        local item_prefab = args.prefab or args.item
        if not valid_prefab(target_prefab) then return false, "unsafe_give_target" end
        if not SAFE_GIVE_TARGETS[target_prefab] then return false, "unsafe_give_target" end
        if not valid_prefab(item_prefab) then return false, "invalid_prefab" end

        if target_prefab == "birdcage" and item_prefab == "monstermeat" then
            return false, "raw_monstermeat_rejected"
        end
        if target_prefab == "pigman" and G.TheWorld and G.TheWorld.state and G.TheWorld.state.isfullmoon == true then
            return false, "pigman_fullmoon_blocked"
        end
        if target_prefab == "bunnyman" and has_bunnyman_forbidden_meat(a, item_prefab) then
            return false, "bunnyman_meat_forbidden"
        end

        local item, item_reason = find_give_item(a, target_prefab, item_prefab)
        if not item then return false, item_reason end

        local target, target_reason = find_give_target(a, args)
        if not target then return false, target_reason end

        q.ng_give_target = target
        q.ng_give_target_prefab = target_prefab
        q.ng_give_item_prefab = item_prefab
        q.ng_next_move = 0
        return true
    end

    local function start_kite_to_landmark(a, q, r)
        local args = q.args or {}
        local landmark = args.target_landmark
        if not valid_prefab(landmark) or not VALID_KITE_LANDMARKS[landmark] then
            return false, "invalid_target_landmark"
        end
        if not finite(args.x) or not finite(args.z) then
            return false, "invalid_coordinates"
        end

        local cx, cz = resolve_camp_anchor(a, q, r)
        if cx and cz and dist2d(args.x, args.z, cx, cz) < 36.0 then
            return false, "never_kite_toward_camp"
        end

        local dx, dz
        if E.valid_point(a, args.x, args.z, 60) then
            dx, dz = args.x, args.z
        else
            for _, rad in ipairs({ 1, 2, 3 }) do
                for n = 0, 7 do
                    local tx = args.x + math.cos(n * math.pi / 4) * rad
                    local tz = args.z + math.sin(n * math.pi / 4) * rad
                    if E.valid_point(a, tx, tz, 60) and (not cx or dist2d(tx, tz, cx, cz) >= 36.0) then
                        dx, dz = tx, tz
                        break
                    end
                end
                if dx then break end
            end
        end
        if not dx then return false, "invalid_destination" end

        q.ng_kite_landmark = landmark
        q.ng_kite_x = dx
        q.ng_kite_z = dz
        q.ng_kite_last_x, q.ng_kite_last_z = E.position(a)
        q.ng_kite_progress = E.now()
        q.ng_kite_deadline = E.now() + 15.0
        q.ng_kite_next_move = E.now() + 1.0
        E.move(a, dx, dz)
        return true
    end

    local function is_valid_sleep_structure(a, e, expected_prefab, allow_self)
        if not e or not e:IsValid() or e == a or e:HasTag("INLIMBO") or e:HasTag("burnt") then
            return false
        end
        if not SAFE_SLEEP_STRUCTURES[e.prefab] or e.prefab ~= expected_prefab then
            return false
        end
        local c = e.components or {}
        if c.burnable and c.burnable.IsBurning and c.burnable:IsBurning() then
            return false
        end
        local sb = c.sleepingbag
        if not sb then
            return false
        end
        local in_use = (sb.InUse and sb:InUse()) or sb.sleeper ~= nil
        if in_use and not (allow_self and sb.sleeper == a) then
            return false
        end
        if E.distance(a, e) > 20 then
            return false
        end
        return true
    end

    local function find_sleep_target(a, args, prefab)
        if args.target_guid ~= nil then
            if not valid_guid(args.target_guid) then
                return nil, "invalid_target_guid"
            end
            local e = G.Ents and G.Ents[args.target_guid]
            if not is_valid_sleep_structure(a, e, prefab, false) then
                return nil, "sleep_structure_unavailable"
            end
            return e
        end
        local ax, az = E.position(a)
        local best, best_d
        for _, e in ipairs(G.TheSim:FindEntities(ax, 0, az, 20, nil, { "INLIMBO", "FX", "DECOR" })) do
            if is_valid_sleep_structure(a, e, prefab, false) then
                local d = E.distance(a, e)
                if not best_d or d < best_d then
                    best, best_d = e, d
                end
            end
        end
        if not best then
            return nil, "sleep_structure_unavailable"
        end
        return best
    end

    local function wake_up(a, target)
        local bag = target
        if (not bag or not bag:IsValid()) and a and a:IsValid() then
            bag = a.sleepingbag or (a.components and a.components.sleepingbaguser and a.components.sleepingbaguser.bed)
        end
        if bag and bag:IsValid() and bag.components and bag.components.sleepingbag
            and bag.components.sleepingbag.sleeper == a
            and bag.components.sleepingbag.DoWakeUp then
            pcall(bag.components.sleepingbag.DoWakeUp, bag.components.sleepingbag)
        end
        if a and a:IsValid() and a.components then
            local sbu = a.components.sleepingbaguser
            if sbu then
                if a.sleepingbag == nil and sbu.bed ~= nil then
                    sbu.bed = nil
                elseif sbu.bed ~= nil and sbu.DoWakeUp then
                    pcall(sbu.DoWakeUp, sbu)
                    sbu.bed = nil
                end
            end
            if a.components.grue and a.components.grue.RemoveImmunity then
                pcall(a.components.grue.RemoveImmunity, a.components.grue, "sleeping")
            end
        end
    end

    local function sleep_summary(a, q, target)
        local h = a and a:IsValid() and a.components and a.components.health or nil
        local s = a and a:IsValid() and a.components and a.components.sanity or nil
        local hu = a and a:IsValid() and a.components and a.components.hunger or nil
        local elapsed = q.sleep_started and math.max(0, E.now() - q.sleep_started) or 0
        return {
            prefab = q.ng_sleep_prefab,
            target_guid = (target and target:IsValid() and target.GUID) or q.ng_sleep_guid,
            health_before = q.hp_before,
            health_after = h and round2(h.currenthealth) or nil,
            sanity_before = q.sanity_before,
            sanity_after = s and round2(s.current) or nil,
            hunger_before = q.hunger_before,
            hunger_after = hu and round2(hu.current) or nil,
            slept_seconds = round2(elapsed),
        }
    end

    local function start_sleep_in_tent(a, q, r)
        local args = q.args or {}
        local prefab = args.prefab
        if prefab == nil then
            prefab = "tent"
        end
        if not valid_prefab(prefab) or not SAFE_SLEEP_STRUCTURES[prefab] then
            return false, "invalid_sleep_structure"
        end

        if args.target_guid ~= nil and not valid_guid(args.target_guid) then
            return false, "invalid_target_guid"
        end

        local min_hunger_ratio = args.min_hunger_ratio
        if min_hunger_ratio == nil then
            min_hunger_ratio = 0.25
        elseif not finite(min_hunger_ratio) or min_hunger_ratio < 0.15 or min_hunger_ratio > 0.80 then
            return false, "invalid_min_hunger_ratio"
        end

        local max_duration_s = args.max_duration_s
        if max_duration_s == nil then
            max_duration_s = 90
        elseif not finite(max_duration_s) or max_duration_s < 2 or max_duration_s > 300 then
            return false, "invalid_max_duration"
        end

        if a.prefab == "wickerbottom" or (a.HasTag and a:HasTag("insomniac")) then
            return false, "insomniac_cannot_sleep"
        end

        local wstate = G.TheWorld and G.TheWorld.state or {}
        if prefab == "tent" then
            if not (wstate.isdusk == true or wstate.isnight == true) then
                return false, "tent_requires_dusk_or_night"
            end
        elseif prefab == "siestahut" then
            if wstate.isday ~= true then
                return false, "siestahut_requires_day"
            end
        end

        local hunger = a.components and a.components.hunger
        local hunger_ratio = (hunger and type(hunger.max) == "number" and hunger.max > 0)
            and (hunger.current / hunger.max) or 0
        if not hunger or hunger_ratio <= 0.45 then
            return false, "hunger_too_low_to_sleep"
        end

        if E.threats and #E.threats(a) > 0 then
            return false, "threat_nearby_cannot_sleep"
        end

        local target, reason = find_sleep_target(a, args, prefab)
        if not target then
            return false, reason
        end

        q.ng_sleep_prefab = prefab
        q.ng_sleep_target = target
        q.ng_sleep_guid = target.GUID
        q.ng_sleep_min_hunger = min_hunger_ratio
        q.ng_sleep_max_duration = max_duration_s
        q.sleeping = false
        q.sleep_started = nil
        q.ng_next_move = 0
        return true
    end

    -- -----------------------------------------------------------------------
    -- Step handlers
    -- -----------------------------------------------------------------------

    local function step_use_inventory_item(a, q, r)
        if is_busy(a) then return end
        local prefab = q.ng_prefab
        local args = q.args or {}
        local entries = find_carried_entries(a, function(i)
            return i.prefab == prefab and item_usable(i)
        end)
        local item = entries[1] and entries[1].item
        if not item and not WATHGRITHR_BATTLESONGS[prefab] then
            item = find_all_items(a, function(i)
                return i.prefab == prefab and item_usable(i)
            end)[1]
            if not item then return "failed", "item_not_carried", { prefab = prefab } end
        end

        local cost = WICKER_BOOK_SANITY_COST[prefab]
        if cost then
            if a.prefab ~= "wickerbottom" then
                return "failed", "wickerbottom_only", { prefab = prefab }
            end
            local san = a.components and a.components.sanity
            local cur_san = san and san.current or 0
            local max_san = san and san.max or 250
            if max_san <= 0 or ((cur_san - cost) / max_san) <= 0.25 then
                return "failed", "book_sanity_too_low", { prefab = prefab }
            end
            if prefab == "book_tentacles" then
                local cx, cz = resolve_camp_anchor(a, q, r)
                if cx and cz then
                    local ax, az = E.position(a)
                    if dist2d(ax, az, cx, cz) < 40.0 then
                        return "failed", "book_tentacles_too_close_to_camp", { prefab = prefab }
                    end
                end
            end

            local gardening = prefab=="book_horticulture" or prefab=="book_horticulture_upgraded"
            if gardening then
                local garden=require("jev_seed_breeding").garden(G,E,a)
                if garden.settling then return "failed","growth_pending",{prefab=prefab} end
                if garden.candidates==0 then return "failed","no_growing_plants",{prefab=prefab} end
            end
            local call_ok, read_ok, read_reason
            if a.components and a.components.reader and a.components.reader.Read then
                call_ok, read_ok, read_reason = pcall(function()
                    return a.components.reader:Read(item)
                end)
            elseif item.components and item.components.book and item.components.book.OnRead then
                call_ok, read_ok, read_reason = pcall(function()
                    return item.components.book:OnRead(a)
                end)
            else
                return "failed", "book_component_missing", { prefab = prefab }
            end
            if not call_ok then
                return "failed", "book_read_error", { prefab = prefab }
            end
            if read_ok ~= true then
                local why = (type(read_reason) == "string" and read_reason ~= "") and read_reason or "book_read_failed"
                return "failed", why, { prefab = prefab }
            end
            -- Native Book:OnRead owns both charges, including any character modifiers.
            local uses_left = (item:IsValid() and item.components.finiteuses and item.components.finiteuses.GetUses)
                and item.components.finiteuses:GetUses() or 0
            if gardening then a._jev_trial_ready=E.now()+8 end
            return "completed", "book_read", {
                prefab = prefab,
                uses_left = uses_left,
                sanity_after = san and round2(san.current) or nil,
            }

        elseif WATHGRITHR_BATTLESONGS[prefab] then
            local reason = song_blocker(a, prefab, item)
            if reason then return "failed", reason, { prefab = prefab } end
            local si = a.components.singinginspiration
            local before_raw = si.current or 0
            local before_insp = round2(before_raw)
            local before_count = #(si.active_songs or {})
            local instant = item.songdata.INSTANT == true
            local ok = pcall(function() item.components.singable:Sing(a) end)
            if not ok then return "failed", "sing_error", { prefab = prefab } end
            local activated
            if instant then
                local recharge = item.components and item.components.rechargeable
                -- A rounded-up snapshot must not turn a no-op into a successful cast.
                activated = (si.current and si.current < before_insp and si.current < before_raw)
                    or (recharge and not recharge:IsCharged())
            else
                activated = si.IsSongActive and si:IsSongActive(item.songdata) == true
            end
            if not activated then
                return "failed", "song_did_not_activate", { prefab = prefab, active_count_before = before_count }
            end
            return "completed", "song_sung", {
                prefab = prefab, instant = instant, inspiration_before = before_insp,
                inspiration_after = round2(si.current or 0), available_slots = si.available_slots or 0,
                active_songs = active_song_names(si),
            }
        elseif prefab == "panflute" then
            local uses_before = item.components.finiteuses and item.components.finiteuses.GetUses
                and item.components.finiteuses:GetUses() or nil
            local call_ok, play_ok
            if item.components and item.components.instrument and item.components.instrument.Play then
                call_ok, play_ok = pcall(function()
                    return item.components.instrument:Play(a)
                end)
            elseif G.ACTIONS and G.ACTIONS.PLAY and G.ACTIONS.PLAY.fn then
                call_ok, play_ok = pcall(function()
                    return G.ACTIONS.PLAY.fn({ doer = a, invobject = item })
                end)
            else
                return "failed", "instrument_component_missing", { prefab = prefab }
            end
            if not call_ok or play_ok == false then
                return "failed", "panflute_play_failed", { prefab = prefab }
            end
            if uses_before and item:IsValid() and item.components.finiteuses
                and item.components.finiteuses.GetUses and item.components.finiteuses:GetUses() >= uses_before then
                item.components.finiteuses:Use(1)
            end
            local uses_left = (item:IsValid() and item.components.finiteuses and item.components.finiteuses.GetUses)
                and item.components.finiteuses:GetUses() or 0
            return "completed", "panflute_played", { prefab = prefab, uses_left = uses_left }

        elseif HEALER_ITEMS[prefab] then
            local call_ok, heal_ok
            if item.components and item.components.healer and item.components.healer.Heal then
                call_ok, heal_ok = pcall(function()
                    return item.components.healer:Heal(a, a)
                end)
            elseif item.components and item.components.maxhealer and item.components.maxhealer.Heal then
                call_ok, heal_ok = pcall(function()
                    return item.components.maxhealer:Heal(a)
                end)
            elseif G.ACTIONS and G.ACTIONS.HEAL and G.ACTIONS.HEAL.fn then
                call_ok, heal_ok = pcall(function()
                    return G.ACTIONS.HEAL.fn({ doer = a, target = a, invobject = item })
                end)
            else
                return "failed", "healer_component_missing", { prefab = prefab }
            end
            if not call_ok or heal_ok == false then
                return "failed", "heal_failed", { prefab = prefab }
            end
            return "completed", "item_used", {
                prefab = prefab,
                count_left = inventory_count(a, prefab),
                health = a.components.health and round2(a.components.health.currenthealth) or nil,
            }

        elseif prefab == "sewing_kit" then
            if not (item.components and item.components.sewing and item.components.sewing.DoSewing) then
                return "failed", "sewing_component_missing", { prefab = prefab }
            end
            local target = find_sew_target(a, item, args.target_guid)
            if not target then
                return "failed", "no_sewable_target", { prefab = prefab }
            end
            local call_ok, sew_ok = pcall(function()
                return item.components.sewing:DoSewing(target, a)
            end)
            if not call_ok or sew_ok == false then
                return "failed", "sewing_failed", { prefab = prefab, target_prefab = target.prefab }
            end
            local uses_left = (item:IsValid() and item.components.finiteuses and item.components.finiteuses.GetUses)
                and item.components.finiteuses:GetUses() or 0
            return "completed", "item_repaired", {
                prefab = prefab,
                target_prefab = target.prefab,
                target_guid = target.GUID,
                uses_left = uses_left,
            }
        end

        return "failed", "not_in_use_whitelist", { prefab = prefab }
    end

    local function step_ignite_ground_item(a, q, r)
        local target = q.ng_ignite_target
        if q.ng_ignite_phase == "retreat" then
            local ax, az = E.position(a)
            local d = dist2d(ax, az, q.ng_lit_x, q.ng_lit_z)
            local arrived = (not q.ng_retreat_dest)
                or (dist2d(ax, az, q.ng_retreat_dest.x, q.ng_retreat_dest.z) <= 1.5)
            if d >= 7.0 or arrived or E.now() >= (q.ng_retreat_deadline or 0) then
                E.stop(a)
                return "completed", "explosive_ignited", {
                    prefab = q.ng_ignite_prefab,
                    target_guid = q.ng_ignite_guid,
                    x = round2(q.ng_lit_x),
                    z = round2(q.ng_lit_z),
                    retreat_distance = round2(d),
                }
            end
            if q.ng_retreat_dest and not is_busy(a) and E.now() >= (q.ng_next_move or 0) then
                q.ng_next_move = E.now() + 0.5
                E.move(a, q.ng_retreat_dest.x, q.ng_retreat_dest.z)
            end
            return
        end

        if not is_valid_ground_explosive(target, q.ng_ignite_prefab) then
            return "failed", "ignite_target_unavailable", { prefab = q.ng_ignite_prefab }
        end
        if not find_ignition_source(a) then
            return "failed", "no_ignition_source", { prefab = q.ng_ignite_prefab }
        end

        local tx, tz = E.position(target)
        local cx, cz = resolve_camp_anchor(a, q, r)
        if cx and cz and dist2d(tx, tz, cx, cz) < 36.0 then
            return "failed", "too_close_to_camp", { prefab = q.ng_ignite_prefab }
        end
        if has_nearby_sensitive_structure(a, target, tx, tz) then
            return "failed", "too_close_to_structure", { prefab = q.ng_ignite_prefab }
        end

        if E.distance(a, target) > 3.0 then
            if E.now() >= (q.ng_next_move or 0) then
                q.ng_next_move = E.now() + 0.8
                E.move(a, tx, tz)
            end
            return
        end

        if is_busy(a) then return end
        E.stop(a)
        local burn = target.components and target.components.burnable
        if not burn or not burn.Ignite then
            return "failed", "target_not_burnable", { prefab = q.ng_ignite_prefab }
        end
        local call_ok = pcall(function()
            burn:Ignite(true, a, a)
        end)
        if not call_ok then
            return "failed", "ignite_failed", { prefab = q.ng_ignite_prefab }
        end

        q.ng_ignite_phase = "retreat"
        q.ng_lit_x, q.ng_lit_z = tx, tz
        q.ng_retreat_deadline = E.now() + 4.0
        q.ng_retreat_dest = choose_retreat_point(a, tx, tz)
        if q.ng_retreat_dest then
            q.ng_next_move = E.now() + 0.5
            E.move(a, q.ng_retreat_dest.x, q.ng_retreat_dest.z)
        end
        return
    end

    local function step_drop_item_stack(a, q, r)
        if is_busy(a) then return end
        local prefab = q.ng_drop_prefab
        local whole_stack = q.ng_drop_whole
        local count = q.ng_drop_count
        if PROTECTED_DROP_ITEMS[prefab] then
            return "failed", "protected_item", { prefab = prefab }
        end
        local ok_night, night_reason = validate_drop_night_safety(a, prefab, count or 1, whole_stack)
        if not ok_night then
            return "failed", night_reason, { prefab = prefab }
        end
        local x, z = E.position(a)
        if not E.valid_point(a, x, z, 0) then
            return "failed", "unsafe_drop_position", { prefab = prefab }
        end

        local inv = a.components.inventory
        local before = inventory_count(a, prefab)
        local drop_pt = G.Vector3(x, 0, z)

        local function drop(...)
            return CampMemory.set_aside(a,inv:DropItem(...),E.now())
        end
        if whole_stack then
            local entries = find_carried_entries(a, function(i)
                return i.prefab == prefab and transferable(i)
            end)
            if #entries == 0 then
                return "failed", "item_not_carried", { prefab = prefab, dropped = 0 }
            end
            drop(entries[1].item, true, false, drop_pt, true)
        else
            local remaining = count
            while remaining > 0 do
                local entries = find_carried_entries(a, function(i)
                    return i.prefab == prefab and transferable(i)
                end)
                if #entries == 0 then break end
                local item = entries[1].item
                local sz = stack_size(item)
                if remaining >= sz then
                    local dropped = drop(item, true, false, drop_pt, true)
                    if not dropped then break end
                    remaining = remaining - sz
                elseif remaining == 1 then
                    local dropped = drop(item, false, false, drop_pt, true)
                    if not dropped then break end
                    remaining = remaining - 1
                elseif item.components.stackable and item.components.stackable.Get then
                    local split = item.components.stackable:Get(remaining)
                    if not split or not split:IsValid() then break end
                    if split.Transform then
                        split.Transform:SetPosition(x, 0, z)
                    end
                    if split.components and split.components.inventoryitem
                        and split.components.inventoryitem.OnDropped then
                        split.components.inventoryitem:OnDropped(false)
                    end
                    CampMemory.set_aside(a,split,E.now())
                    remaining = 0
                else
                    local dropped = drop(item, false, false, drop_pt, true)
                    if not dropped then break end
                    remaining = remaining - 1
                end
            end
        end

        local after = inventory_count(a, prefab)
        local dropped_total = before - after
        if dropped_total <= 0 then
            return "failed", "drop_not_confirmed", { prefab = prefab, dropped = 0 }
        end
        return "completed", "stack_dropped", { prefab = prefab, dropped = dropped_total }
    end

    local function step_deploy_structure_item(a, q, r)
        if q.rabbit_hole then return step_rabbit_trap(a,q,r) end
        local prefab = q.ng_deploy_prefab
        local tx, tz = q.ng_deploy_x, q.ng_deploy_z

        local entries = find_carried_entries(a, function(i)
            return i.prefab == prefab and i.components and i.components.deployable ~= nil
        end)
        if #entries == 0 then
            return "failed", "deployable_not_carried", { prefab = prefab }
        end

        local ax, az = E.position(a)
        if dist2d(ax, az, tx, tz) > 3.0 then
            if E.now() >= (q.ng_next_move or 0) then
                q.ng_next_move = E.now() + 0.8
                E.move(a, tx, tz)
            end
            return
        end

        if is_busy(a) then return end
        E.stop(a)

        local entry = entries[1]
        local item = entry.item
        local pt = G.Vector3(tx, 0, tz)
        local can_ok, can_reason = item.components.deployable:CanDeploy(pt, nil, a)
        if not can_ok then
            local why = (type(can_reason) == "string" and can_reason ~= "") and can_reason or "cannot_deploy"
            return "failed", why, { prefab = prefab, x = round2(tx), z = round2(tz) }
        end

        local before = inventory_count(a, prefab)
        local store = entry.store
        local obj = store and store.RemoveItem and store:RemoveItem(item, false) or item
        if not obj or not obj:IsValid() then
            return "failed", "deploy_remove_failed", { prefab = prefab }
        end

        local call_ok, dep_ok = pcall(function()
            return obj.components.deployable:Deploy(pt, a)
        end)
        if not call_ok or not dep_ok then
            if obj:IsValid() then
                if store and store.GiveItem then
                    store:GiveItem(obj)
                elseif a.components.inventory then
                    a.components.inventory:GiveItem(obj)
                end
            end
            return "failed", "deploy_failed", { prefab = prefab, x = round2(tx), z = round2(tz) }
        end

        local after = inventory_count(a, prefab)
        if before - after < 1 then
            return "failed", "deploy_not_confirmed", { prefab = prefab, x = round2(tx), z = round2(tz) }
        end

        return "completed", "structure_deployed", {
            prefab = prefab,
            x = round2(tx),
            z = round2(tz),
        }
    end

    local function step_give_entity(a, q, r)
        local target = q.ng_give_target
        local target_prefab = q.ng_give_target_prefab
        local item_prefab = q.ng_give_item_prefab

        if target_prefab == "pigman" and G.TheWorld and G.TheWorld.state and G.TheWorld.state.isfullmoon == true then
            return "failed", "pigman_fullmoon_blocked", { target_prefab = target_prefab, prefab = item_prefab }
        end
        if target_prefab == "bunnyman" and has_bunnyman_forbidden_meat(a, item_prefab) then
            return "failed", "bunnyman_meat_forbidden", { target_prefab = target_prefab, prefab = item_prefab }
        end
        if not is_valid_give_target(a, target, target_prefab) then
            return "failed", "give_target_unavailable", { target_prefab = target_prefab, prefab = item_prefab }
        end

        local item, item_reason = find_give_item(a, target_prefab, item_prefab)
        if not item then
            return "failed", item_reason, { target_prefab = target_prefab, prefab = item_prefab }
        end

        if E.distance(a, target) > 3.2 then
            if E.now() >= (q.ng_next_move or 0) then
                q.ng_next_move = E.now() + 0.8
                local tx, tz = E.position(target)
                E.move(a, tx, tz)
            end
            return
        end

        if is_busy(a) then return end
        E.stop(a)

        local trader = target.components and target.components.trader
        if not trader or not trader.AcceptGift then
            return "failed", "give_target_unavailable", { target_prefab = target_prefab, prefab = item_prefab }
        end
        if trader.CanAccept and not trader:CanAccept(item, a, 1) then
            return "failed", "target_refused_item", { target_prefab = target_prefab, prefab = item_prefab }
        end

        local before = inventory_count(a, item_prefab)
        local call_ok, accepted = pcall(function()
            return trader:AcceptGift(a, item, 1)
        end)
        if not call_ok or not accepted then
            return "failed", "target_refused_item", {
                target_prefab = target_prefab,
                prefab = item_prefab,
                target_guid = target.GUID,
            }
        end

        local after = inventory_count(a, item_prefab)
        if before - after < 1 then
            return "failed", "give_not_confirmed", {
                target_prefab = target_prefab,
                prefab = item_prefab,
                target_guid = target.GUID,
            }
        end

        return "completed", "entity_given", {
            target_prefab = target_prefab,
            prefab = item_prefab,
            target_guid = target.GUID,
        }
    end

    local function step_kite_to_landmark(a, q, r)
        local ax, az = E.position(a)
        if dist2d(ax, az, q.ng_kite_x, q.ng_kite_z) <= 2.5 then
            E.stop(a)
            return "completed", "arrived_at_landmark", {
                target_landmark = q.ng_kite_landmark,
                x = round2(q.ng_kite_x),
                z = round2(q.ng_kite_z),
            }
        end
        -- Release locomotion before another swing if a shore or collision
        -- pins us. Sideways pathfinding counts as real movement too.
        if q.ng_kite_last_x and dist2d(ax, az, q.ng_kite_last_x, q.ng_kite_last_z) >= .5 then
            q.ng_kite_last_x, q.ng_kite_last_z = ax, az
            q.ng_kite_progress = E.now()
        elseif q.ng_kite_progress and E.now() - q.ng_kite_progress >= 1.5 then
            E.stop(a)
            return "failed", "kite_stalled"
        end
        if E.now() >= (q.ng_kite_deadline or 0) then
            E.stop(a)
            return "failed", "kite_timeout", {
                target_landmark = q.ng_kite_landmark,
                x = round2(q.ng_kite_x),
                z = round2(q.ng_kite_z),
            }
        end
        if E.now() >= (q.ng_kite_next_move or 0) then
            q.ng_kite_next_move = E.now() + 1.0
            E.move(a, q.ng_kite_x, q.ng_kite_z)
        end
        return
    end

    local function step_sleep_in_tent(a, q, r)
        local target = q.ng_sleep_target
        local prefab = q.ng_sleep_prefab
        local wstate = G.TheWorld and G.TheWorld.state or {}

        if not q.sleeping then
            if E.threats and #E.threats(a) > 0 then
                E.stop(a)
                return "failed", "threat_nearby_cannot_sleep", { prefab = prefab, target_guid = q.ng_sleep_guid }
            end
            if prefab == "tent" and wstate.isday == true then
                E.stop(a)
                return "failed", "tent_requires_dusk_or_night", { prefab = prefab, target_guid = q.ng_sleep_guid }
            elseif prefab == "siestahut" and wstate.isday ~= true then
                E.stop(a)
                return "failed", "siestahut_requires_day", { prefab = prefab, target_guid = q.ng_sleep_guid }
            end
            if not is_valid_sleep_structure(a, target, prefab, true) then
                E.stop(a)
                return "failed", "sleep_structure_unavailable", { prefab = prefab, target_guid = q.ng_sleep_guid }
            end

            if E.distance(a, target) > 3.2 then
                if E.now() >= (q.ng_next_move or 0) then
                    q.ng_next_move = E.now() + 1.0
                    local tx, tz = E.position(target)
                    E.move(a, tx, tz)
                end
                return
            end

            if is_busy(a) then return end
            E.stop(a)

            local sb = target.components and target.components.sleepingbag
            if not sb or not sb.DoSleep then
                return "failed", "sleep_structure_unavailable", { prefab = prefab, target_guid = target.GUID }
            end

            local h = a.components and a.components.health
            local s = a.components and a.components.sanity
            local hu = a.components and a.components.hunger
            local hp_before = h and round2(h.currenthealth) or nil
            local sanity_before = s and round2(s.current) or nil
            local hunger_before = hu and round2(hu.current) or nil

            local call_ok = pcall(sb.DoSleep, sb, a)
            local sbu = a.components and a.components.sleepingbaguser
            local is_sleeping = call_ok and (
                sb.sleeper == a
                or (a.HasTag and a:HasTag("sleeping"))
                or (sbu and sbu.bed == target)
            )
            if not is_sleeping then
                return "failed", "sleep_rejected", { prefab = prefab, target_guid = target.GUID }
            end
            -- Direct sb:DoSleep skips SGwilson's "tent" state which adds grue "sleeping" immunity.
            if a.components and a.components.grue and a.components.grue.AddImmunity then
                pcall(a.components.grue.AddImmunity, a.components.grue, "sleeping")
            end

            q.sleeping = true
            q.sleep_had_sleeper = (sb.sleeper == a)
            q.sleep_started = E.now()
            q.hp_before = hp_before
            q.sanity_before = sanity_before
            q.hunger_before = hunger_before
            return
        end

        local sb = target and target:IsValid() and target.components and target.components.sleepingbag or nil
        local sbu = a.components and a.components.sleepingbaguser or nil
        local still_in_bag = target and target:IsValid() and sb ~= nil
            and (sb.sleeper == a or (not q.sleep_had_sleeper and (a.sleepingbag == target or (a.HasTag and a:HasTag("sleeping")))))
        if not still_in_bag then
            wake_up(a, target)
            q.sleeping = false
            return "completed", "woke_up", sleep_summary(a, q, target)
        end

        if (prefab == "tent" and wstate.isday == true) or (prefab == "siestahut" and wstate.isday ~= true) then
            wake_up(a, target)
            q.sleeping = false
            return "completed", "woke_phase_changed", sleep_summary(a, q, target)
        end

        if E.threats and #E.threats(a) > 0 then
            wake_up(a, target)
            q.sleeping = false
            return "completed", "woke_threat_detected", sleep_summary(a, q, target)
        end

        local hu = a.components and a.components.hunger
        local hu_ratio = (hu and type(hu.max) == "number" and hu.max > 0) and (hu.current / hu.max) or 1
        if hu_ratio <= q.ng_sleep_min_hunger then
            wake_up(a, target)
            q.sleeping = false
            return "completed", "woke_low_hunger", sleep_summary(a, q, target)
        end

        local elapsed = E.now() - (q.sleep_started or E.now())
        if elapsed >= q.ng_sleep_max_duration then
            wake_up(a, target)
            q.sleeping = false
            return "completed", "woke_duration_elapsed", sleep_summary(a, q, target)
        end

        local h = a.components and a.components.health
        local s = a.components and a.components.sanity
        local hp_ratio = (h and type(h.maxhealth) == "number" and h.maxhealth > 0) and (h.currenthealth / h.maxhealth) or 1
        local san_ratio = (s and type(s.max) == "number" and s.max > 0) and (s.current / s.max) or 1
        if elapsed >= 2.0 and hp_ratio >= 0.98 and san_ratio >= 0.95 then
            wake_up(a, target)
            q.sleeping = false
            return "completed", "woke_rested", sleep_summary(a, q, target)
        end

        return
    end

    -- -----------------------------------------------------------------------
    -- Public Dispatch
    -- -----------------------------------------------------------------------

    function P.start(a, q, r)
        local op = q and q.op
        if op == "use_inventory_item" then return start_use_inventory_item(a, q, r)
        elseif op == "ignite_ground_item" then return start_ignite_ground_item(a, q, r)
        elseif op == "drop_item_stack" then return start_drop_item_stack(a, q, r)
        elseif op == "prepare_rabbit" then
            if not meal_target(a,q,r) then return false,"rabbit_unavailable" end
            return true
        elseif op == "check_rabbit_trap" then
            if not own_trap(a,G.Ents[q.args.target_guid]) then return false,"trap_unavailable" end
            return true
        elseif op == "deploy_structure_item" then return start_deploy_structure_item(a, q, r)
        elseif op == "give_entity" then return start_give_entity(a, q, r)
        elseif op == "kite_to_landmark" then return start_kite_to_landmark(a, q, r)
        elseif op == "sleep_in_tent" then return start_sleep_in_tent(a, q, r)
        end
        return false, "unsupported_nextgen_op"
    end

    function P.step(a, q, r)
        local op = q and q.op
        if op == "use_inventory_item" then return step_use_inventory_item(a, q, r)
        elseif op == "ignite_ground_item" then return step_ignite_ground_item(a, q, r)
        elseif op == "drop_item_stack" then return step_drop_item_stack(a, q, r)
        elseif op == "prepare_rabbit" then return step_prepare_rabbit(a,q,r)
        elseif op == "check_rabbit_trap" then return step_check_trap(a,q,r)
        elseif op == "deploy_structure_item" then return step_deploy_structure_item(a, q, r)
        elseif op == "give_entity" then return step_give_entity(a, q, r)
        elseif op == "kite_to_landmark" then return step_kite_to_landmark(a, q, r)
        elseif op == "sleep_in_tent" then return step_sleep_in_tent(a, q, r)
        end
        return "failed", "unsupported_nextgen_op"
    end

    return P
end

return M
