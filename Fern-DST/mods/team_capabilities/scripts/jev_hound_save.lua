-- Only the native save-reference table can identify a restored entity.
local M={}
local anchors={researchlab=true,researchlab2=true,firepit=true,treasurechest=true}

local function guid(v)
    return type(v)=="number" and v>0 and v<2^53 and v%1==0
end

local function keeper_ok(a,owner)
    -- LoadPostPass runs before the controller rebinds the companion.
    return type(owner)=="string" and owner~="" and type(a)=="table" and a.IsValid and a:IsValid()
        and (not a.userid or a.userid=="") and a._jev_companion_id=="buddy2"
        and a._jev_companion_created_for==owner
        and (not a._jev_companion_owner or a._jev_companion_owner==owner)
end

local function finite(n)
    return type(n)=="number" and math.abs(n)<math.huge
end

local function record(e)
    if type(e)~="table" or not e.IsValid or not e:IsValid() or not guid(e.GUID)
        or e.persists==false or not e.Transform or not e.HasTag
        or e:HasTag("burnt") or e:HasTag("INLIMBO") then return end
    local x,_,z=e.Transform:GetWorldPosition()
    if finite(x) and finite(z) then
        return {guid=e.GUID,prefab=e.prefab,x=x,z=z}
    end
end

local function matches(saved,live)
    -- EntityScript:GetSaveRecord rounds world coordinates to 0.001.
    return live and saved.prefab==live.prefab and finite(saved.x) and finite(saved.z)
        and math.abs(saved.x-live.x)<.01 and math.abs(saved.z-live.z)<.01
end

function M.pack(team,owner,tools)
    if type(team)~="table" or not keeper_ok(team.keeper,owner) or type(team.known)~="table" then return end
    local anchor=record(team.anchor)
    if not anchor or not anchors[anchor.prefab] then return end
    local id="building:"..anchor.guid
    local book=team.keeper._jev_companion_places
    local row=book and book.rows and book.rows[id]
    if not row or row.invalid or row.guid~=anchor.guid or not matches(row,anchor)
        or not book.home or book.home.anchor_id~=id or not team.home or team.home.anchor_id~=id then return end
    local data={version=1,owner=owner,anchor=anchor,traps={}}
    local refs={anchor.guid}
    for old,item in pairs(team.known) do
        local entry=record(item)
        if entry and entry.guid==old and entry.prefab=="trap_teeth" and item._jev_teeth_owner==owner then
            local state=tools.state(item)
            if state=="armed" or state=="spent" then
                entry.state=state
                data.traps[#data.traps+1]=entry
                refs[#refs+1]=old
                if #data.traps==3 then break end
            end
        end
    end
    return data,refs
end

local function resolve(saved,newents)
    if type(saved)~="table" or not guid(saved.guid) then return end
    local entry=newents[saved.guid]
    local e=type(entry)=="table" and entry.entity
    local live=record(e)
    if matches(saved,live) then return e,live end
end

function M.unpack(data,owner,keeper,newents,tools)
    if type(data)~="table" or data.version~=1 or data.owner~=owner or type(data.traps)~="table"
        or type(newents)~="table" or not keeper_ok(keeper,owner) then return end
    local anchor,row=resolve(data.anchor,newents)
    if not anchor or not anchors[row.prefab] then return end
    local id="building:"..row.guid
    local book=keeper._jev_companion_places
    if book and book.home and book.home.anchor_id~=id then return end
    row.id,row.name,row.last_seen_at=id,row.prefab,0
    local home={id="home:1",anchor_id=id,prefab=row.prefab,x=row.x,z=row.z}
    local known={}
    for i=1,3 do
        local saved=data.traps[i]
        local item=resolve(saved,newents)
        if item and item.prefab=="trap_teeth" and not known[item.GUID]
            and (not item._jev_teeth_owner or item._jev_teeth_owner==owner)
            and (saved.state=="armed" or saved.state=="spent") and tools.state(item)==saved.state
            and tools.restore_owner(item,owner) then
            known[item.GUID]=item
        end
    end
    keeper._jev_companion_places={home=home,home_revision=1,rows={[id]=row},order={id}}
    return {keeper=keeper,home=home,anchor=anchor,known=known}
end

return M
