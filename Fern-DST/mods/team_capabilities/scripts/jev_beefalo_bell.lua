-- Ordinary bell only. The planner picks the animal, route and time to disengage.
-- A bell carried for husbandry must never be mistaken for our hunting bell.
local M={}
local LURE_NAME="小远"

function M.attach(bell)
    local save,load=bell.OnSave,bell.OnLoad
    bell.OnSave=function(inst,data,...)
        if inst._jev_lure_owner and inst:GetBeefalo()==inst._jev_lure_target and inst._jev_lure_target then
            data.jev_lure_owner=inst._jev_lure_owner
        end
        if save then return save(inst,data,...) end
    end
    bell.OnLoad=function(inst,data,...)
        if load then load(inst,data,...) end
        if data and data.jev_lure_owner and inst:GetBeefalo() then
            inst._jev_lure_owner=data.jev_lure_owner
            inst._jev_lure_target=inst:GetBeefalo()
        end
    end
    local cleanup=bell.CleanUpBell
    bell.CleanUpBell=function(inst,...)
        inst._jev_lure_owner=nil
        inst._jev_lure_target=nil
        return cleanup(inst,...)
    end
end

-- Klei also registers spawned player prefabs in AllPlayers. Permit only
-- our own managed NPCs alongside the host, never another human or unknown bot.
function M.host_party(G,a)
    local found=false
    for _,p in ipairs(G.AllPlayers or {}) do
        if p==a then
            found=true
        elseif not a.userid or a.userid=="" or (p.userid and p.userid~="")
            or not p._jev_companion_slot or p._jev_companion_slot.host_manager
            or p._jev_companion_owner~=a.userid or p._jev_companion_created_for~=a.userid then
            return false
        end
    end
    return found
end

function M.new(G,E,push)
    local B={}
    local function managed(a)
        return a.userid and a.userid~="" and M.host_party(G,a)
            and E.is_host_manager and E.is_host_manager(a) and G.TheSim
            and G.ACTIONS.USEITEMON and G.ACTIONS.STOPUSINGITEM
    end

    local function radius()
        -- Combat:ShareTarget applies SpringCombatMod to the base range of 30.
        local range=G.SpringCombatMod and G.SpringCombatMod(30)
            or (G.TheWorld.state.isspring and 30*((G.TUNING or {}).SPRING_COMBAT_MOD or 1.33) or 30)
        return math.ceil(range)+10
    end

    local function visible(a,e)
        return e and e:IsValid() and e.prefab=="beefalo" and not e:HasTag("INLIMBO")
            and e.components.health and not e.components.health:IsDead() and E.distance(a,e)<=20
    end

    local function protected(e)
        local c=e.components
        local d,r=c.domesticatable,c.rideable
        if e:HasTag("baby") or e:HasTag("hitched") or e:HasTag("player") or e:HasTag("companion") or e._jev_companion_owner
            or not d or not r or not c.follower or not e.GetIsInMood or e:GetIsInMood()
            or d:IsDomesticated() or d:GetDomestication()>0 or r:GetRider() or r:IsSaddled()
            or (c.writeable and c.writeable:IsWritten()) or e.yotb_tempcontestbeefalo then
            return true
        end
        return false
    end

    local function isolated(e)
        local x,z=E.position(e)
        local nearby=G.TheSim:FindEntities(x,0,z,radius(),{"beefalo"},{"INLIMBO","player"})
        if not nearby then return false end
        for _,other in ipairs(nearby) do
            if other~=e and other:HasTag("beefalo") and not other:HasTag("player")
                and not (other.components.health and other.components.health:IsDead()) then return false end
        end
        return true
    end

    local function bells(a)
        local empty
        for _,item in ipairs(a.components.inventory:FindItems(function(i)
            return i:IsValid() and (i.prefab=="beef_bell" or i.prefab=="shadow_beef_bell")
        end)) do
            local e=item:GetBeefalo()
            if e then
                if item.prefab=="beef_bell" and item._jev_lure_owner==a.userid
                    and item._jev_lure_target==e and e.components.follower.leader==item
                    and e:GetBeefBellOwner()==a and e.components.writeable
                    and e.components.writeable.text==LURE_NAME then return item,e end
                return nil,nil,true
            end
            if item.prefab=="beef_bell" and item.components.useabletargeteditem:CanInteract() then empty=item end
        end
        return empty
    end

    function B.can_attack(a,e)
        return visible(a,e) and not protected(e) and not e.components.follower.leader
            and not e.components.follower:GetLeader() and G.TheSim and isolated(e) or false
    end

    local function can_bind(e)
        local c=e.components
        return e.SetBeefBellOwner and not protected(e) and not c.follower.leader and not c.follower:GetLeader()
            and c.combat and not c.combat.target and c.writeable and not c.writeable:IsBeingWritten()
            and not (c.burnable and c.burnable:IsBurning()) or false
    end

    function B.scan(a,entities)
        if not managed(a) then return end
        local bell,linked,other=bells(a)
        local rows={}
        local info={radius=radius(),animals=rows,other_bond=other or false,
            bell_guid=bell and bell.GUID,following=linked and linked.GUID}
        local function add(e)
            if not visible(a,e) then return end
            local owned=e==linked
            local wild=can_bind(e)
            local engaged=not owned and e.components.combat and e.components.combat.target==a
            if not owned and not wild and not engaged then return end
            local x,z=E.position(e)
            local clear=isolated(e)
            rows[#rows+1]={guid=e.GUID,x=x,z=z,distance=E.distance(a,e),
                isolated=clear,can_bind=wild and bell~=nil and not linked or false,
                can_release=owned,can_attack=clear and (wild or engaged and B.can_attack(a,e)) or false}
        end
        if linked then add(linked) end
        for _,e in ipairs(entities) do
            if #rows>=6 then break end
            if e~=linked and e.prefab=="beefalo" then add(e) end
        end
        return info
    end

    function B.start(a,q)
        local args=q.args
        local e=G.Ents[args.target_guid]
        local bind=args.bell_action=="bind"
        if not managed(a) or not visible(a,e) then return false,"beefalo_unavailable" end
        if not bind and args.bell_action~="release" then return false,"invalid_bell_action" end
        local bell=bells(a)
        local function valid()
            if not managed(a) or not visible(a,e) then return false end
            local current,linked=bells(a)
            return current==bell and (bind and not linked and can_bind(e) or not bind and linked==e)
        end
        if not bell or not valid() then return false,"bell_or_beefalo_unavailable" end
        local action=G.BufferedAction(a,bind and e or nil,bind and G.ACTIONS.USEITEMON or G.ACTIONS.STOPUSINGITEM,bell)
        action.validfn=valid
        action:AddSuccessAction(function()
            if not bell:IsValid() or not e:IsValid() then return end
            if bind and bell:GetBeefalo()==e and e:GetBeefBellOwner()==a then
                -- Cancelling the native naming prompt immediately unlinks the animal.
                -- Name only the newly bound wild target and re-read the actual link.
                local w=e.components.writeable
                if not w or w.writer~=a or w:IsWritten() then return end
                w:Write(a,LURE_NAME)
                if bell:GetBeefalo()~=e or e:GetBeefBellOwner()~=a or w.text~=LURE_NAME then return end
                bell._jev_lure_owner=a.userid
                bell._jev_lure_target=e
                q.bell_result="beefalo_bound"
            elseif not bind and not bell:GetBeefalo() and not e.components.follower.leader then
                q.bell_result="beefalo_released"
            end
        end)
        return push(a,q,action)
    end

    function B.progress(q)
        if q.bell_result then return "completed",q.bell_result,{target_guid=q.args.target_guid} end
        if q.native_failure or q.native_succeeded then return "failed",q.native_failure or "bell_unconfirmed" end
    end
    return B
end

return M
