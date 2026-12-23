-- Native, asynchronous actions. A true return means submitted, not completed.
local M={}

local function trap(e)
    return e and e:IsValid() and e.prefab=="trap_teeth" and e.components.mine
        and e.components.inventoryitem and not e:HasTag("burnt")
end

local function forget_owner(item)
    -- A player can pick up and redeploy this very same entity.
    item._jev_teeth_owner=nil
    item:RemoveEventCallback("onputininventory",forget_owner)
end

-- A queued action can outlive the controller's permission to run it. The
-- optional predicate may be called repeatedly by BufferedAction:IsValid().
local function permitted(still_safe)
    if still_safe==nil then return true end
    local ok,safe=pcall(still_safe)
    return ok and safe==true
end

function M.new(G,E)
    local tools={}

    function tools.state(e)
        if not trap(e) or e:HasTag("INLIMBO") or e.components.inventoryitem.owner then return nil end
        local mine=e.components.mine
        -- A dropped, inactive trap is neither armed nor a candidate for RESETMINE.
        if mine.inactive then return nil end
        return mine.issprung and "spent" or "armed"
    end

    function tools.restore_owner(item,owner)
        if type(owner)~="string" or owner=="" or not tools.state(item) then return false end
        if item._jev_teeth_owner then return item._jev_teeth_owner==owner end
        item._jev_teeth_owner=owner
        item:ListenForEvent("onputininventory",forget_owner)
        return true
    end

    local function deployable(a,item)
        return trap(item) and item.components.deployable
            and not item.components.inventoryitem.islockedinslot
            and item.components.inventoryitem:GetGrandOwner()==a
            and item.components.deployable:IsDeployable(a)
    end

    function tools.held(a)
        local inv=a.components.inventory
        if not inv then return nil end
        local items=inv:FindItems(function(item) return deployable(a,item) end)
        return items[1]
    end

    local function make(a,id)
        local b=a.components.builder
        local recipe=G.GetValidRecipe(id)
        if not b or not recipe or recipe.product~=id or recipe.placer or (recipe.numtogive or 1)~=1
            or recipe.manufactured or recipe.unlocks_from_skin or #(recipe.ingredients or {})==0
            or #(recipe.character_ingredients or {})>0 or #(recipe.tech_ingredients or {})>0 then
            return false,"unsupported_recipe"
        end
        -- Free build bypasses both ingredient and technology checks.
        if b.freebuildmode then return false,"freebuild_active" end
        b:EvaluateTechTrees()
        local known=b:KnowsRecipe(recipe)
        local learn=b:CanLearn(id)
        if not known and not (learn and G.CanPrototypeRecipe(recipe.level,b.accessible_tech_trees)) then
            return false,"technology_or_unlock_required"
        end
        if not b:HasIngredients(recipe) then return false,"ingredients_missing" end
        -- As in Builder:MakeRecipeFromMenu, capture tech before the delayed BUILD.
        local learned=b:KnowsRecipe(recipe,true)
        local prototype=G.CanPrototypeRecipe(recipe.level,b.accessible_tech_trees_no_temp)
        local accepted=b:MakeRecipe(recipe,nil,0,nil,function()
            if not learned and not prototype then b:ConsumeTempTechBonuses() end
            if not known or (not learned and prototype and learn) then
                b:ActivateCurrentResearchMachine(recipe)
                b:UnlockRecipe(id)
            elseif not recipe.nounlock then
                b:AddRecipe(id)
            end
        end)
        if not accepted then return false,"builder_rejected" end
        return true
    end

    function tools.rope(a) return make(a,"rope") end
    function tools.craft(a) return make(a,"trap_teeth") end

    local function submit(a,action)
        local loco=a.components.locomotor
        if not loco then return false,"missing_locomotor" end
        if not action:TestForStart() then return false,"invalid_action" end
        loco:PushAction(action,true)
        return true
    end

    function tools.deploy(a,x,z,still_safe,on_armed)
        if not permitted(still_safe) then return false,"action_cancelled" end
        local owner=a._jev_companion_owner
        if not owner or owner=="" then return false,"unbound" end
        if type(x)~="number" or type(z)~="number" or not E.valid_point(a,x,z,2) then
            return false,"invalid_deploy_point"
        end
        local item=tools.held(a)
        if not item then return false,"trap_not_carried" end
        local point=G.Vector3(x,0,z)
        local allowed,why=item.components.deployable:CanDeploy(point,nil,a)
        if not allowed then return false,why or "cannot_deploy" end
        local action=G.BufferedAction(a,nil,G.ACTIONS.DEPLOY,item,point)
        action.validfn=function()
            return permitted(still_safe) and a._jev_companion_owner==owner
                and deployable(a,item) and E.valid_point(a,x,z,2)
        end
        action:AddSuccessAction(function()
            -- trap_teeth.ondeploy resets and moves the original inventory entity.
            if tools.state(item)=="armed" and tools.restore_owner(item,owner) then
                if on_armed then on_armed(item) end
            end
        end)
        return submit(a,action)
    end

    function tools.reset(a,e,still_safe)
        if not permitted(still_safe) then return false,"action_cancelled" end
        local owner=a._jev_companion_owner
        if not owner or owner=="" or tools.state(e)~="spent" or e._jev_teeth_owner~=owner then
            return false,"no_owned_spent_trap"
        end
        if E.distance(a,e)>2 then return false,"trap_too_far" end
        local action=G.BufferedAction(a,e,G.ACTIONS.RESETMINE)
        action.validfn=function()
            return permitted(still_safe) and a._jev_companion_owner==owner and e._jev_teeth_owner==owner
                and tools.state(e)=="spent" and E.distance(a,e)<=2
        end
        return submit(a,action)
    end

    return tools
end
return M
