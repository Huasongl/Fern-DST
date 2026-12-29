-- Let the planner choose from Wendy's actual flower wheel. The native spell
-- handles animations, costs and cooldowns. No remote casts or synthetic hits.
local M={}

function M.new(G,E,push,valid_enemy)
    local function wheel(a)
        if not a or a.prefab~="wendy" then return nil,"not_wendy" end
        local c=a.components
        local bond=c.ghostlybond
        local pet=bond and bond.summoned and bond.ghost
        if not pet or not pet:IsValid() or not pet.components.health or pet.components.health:IsDead()
            or pet:HasTag("INLIMBO") then return nil,"sister_not_summoned" end
        local flower=c.inventory and c.inventory:FindItem(function(i)
            return i.prefab=="abigail_flower" and i.components.spellbook and i.components.inventoryitem
                and i.components.inventoryitem:GetGrandOwner()==a
        end)
        if not flower then return nil,"flower_missing" end
        local book=flower.components.spellbook
        if not book:CanBeUsedBy(a) or not c.skilltreeupdater then return nil,"wheel_unavailable" end
        if pet.sg and pet.sg:HasStateTag("nocommand") then return nil,"sister_busy" end
        local cd=c.spellbookcooldowns
        if cd and cd:IsInCooldown("ghostcommand") then return nil,"cooldown" end
        local labels=G.STRINGS.GHOSTCOMMANDS
        local modes={}
        for i,item in ipairs(book.items) do
            if item.label and item.label==labels.ESCAPE and c.skilltreeupdater:IsActivated("wendy_ghostcommand_1")
                and not (cd and cd:IsInCooldown("do_ghost_escape")) and not pet._is_transparent then
                modes.escape=i
            elseif item.label and item.label==labels.ATTACK_AT and c.skilltreeupdater:IsActivated("wendy_ghostcommand_2")
                and not (cd and cd:IsInCooldown("do_ghost_attackat")) and flower.components.aoespell then
                modes.dash=i
            end
        end
        return {pet=pet,flower=flower,book=book,modes=modes}
    end

    local function can_dash(a,pet,e,pos)
        if not valid_enemy(a,e,20) or e.prefab=="beefalo" or e:HasTag("structure")
            or (e.components.follower and e.components.follower.leader) then return false end
        local target=e.components.combat.target
        if not (target==a or target==pet or e:HasTag("hostile") or e.prefab=="frog"
            or e.prefab=="spider" or e.prefab=="spider_warrior"
            or (e.prefab=="tallbird" and E.single_bird and E.single_bird(a,e,E.now()))) then return false end
        -- Vanilla picks the first combatant within 2 of the cast point.
        -- Do not redirect a stale order onto an ally, livestock or another mob.
        local x,_,z=pos:Get()
        local found=G.TheSim:FindEntities(x,0,z,2,{"_health","_combat"},{"DECOR","FX","INLIMBO","NOCLICK"})
        if found[1]~=e then return false end
        for _,v in ipairs(found) do
            if v~=e and v~=a and v~=pet and (v:HasTag("player") or v:HasTag("companion")
                or v._jev_companion_owner or v.prefab=="beefalo" or v.prefab=="pigman"
                or (v.components.follower and v.components.follower.leader)) then return false end
        end
        return true
    end

    local function scan(a,enemies)
        local w,reason=wheel(a)
        if not w then return {reason=reason} end
        local t={flower_guid=w.flower.GUID,escape=w.modes.escape~=nil,dash_targets={}}
        if w.modes.dash then
            for _,row in ipairs(enemies or {}) do
                local e=G.Ents[row.guid]
                if e and e:IsValid() and can_dash(a,w.pet,e,e:GetPosition()) then
                    table.insert(t.dash_targets,row.guid)
                end
            end
        end
        return t
    end

    local function start(a,q)
        local args=q.args
        local mode=args.sister_action
        local w,reason=wheel(a)
        if not w then return false,reason end
        local index=w.modes[mode]
        if not index then return false,"sister_command_unavailable" end
        local e,pos
        if mode=="dash" then
            e=G.Ents[args.target_guid]
            if not e or not e:IsValid() then return false,"enemy_unavailable" end
            pos=e:GetPosition()
            if not can_dash(a,w.pet,e,pos) then return false,"unsafe_dash" end
        end
        if not w.book:SelectSpell(index) then return false,"wheel_unavailable" end
        local action=G.BufferedAction(a,nil,e and G.ACTIONS.CASTAOE or G.ACTIONS.CAST_SPELLBOOK,w.flower,pos)
        if e then action.distance=20 end
        action.validfn=function()
            local live=wheel(a)
            return live and live.flower==w.flower and live.pet==w.pet and live.modes[mode]==index
                and live.book:GetSelectedSpell()==index and (not e or can_dash(a,w.pet,e,pos))
        end
        action:AddSuccessAction(function()
            if w.pet:IsValid() and (mode=="escape" and w.pet._is_transparent or mode=="dash"
                and w.pet.sg and w.pet.sg.currentstate and
                (w.pet.sg.currentstate.name=="abigail_attack_start" or w.pet.sg.currentstate.name=="gestalt_attack")) then
                q.sister_result="abigail_"..mode
            end
        end)
        return push(a,q,action)
    end

    local function progress(q)
        if q.sister_result then return "completed",q.sister_result,{target_guid=q.args.target_guid} end
        if q.native_failure or q.native_succeeded then return "failed",q.native_failure or "sister_unconfirmed" end
    end
    return {scan=scan,start=start,progress=progress}
end

return M
