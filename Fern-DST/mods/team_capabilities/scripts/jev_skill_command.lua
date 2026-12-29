-- Local chat only. No planner, server command or cross-player spending.
local function available(defs, updater, prefab)
    local active=updater:GetActivatedSkills() or {}
    local open,connected={},{}
    for id,node in pairs(defs) do
        if node.lock_open then
            open[id]=node.lock_open(prefab,active,false)==true
        end
        if open[id] or active[id] then
            for _,next_id in ipairs(node.connects or {}) do connected[next_id]=true end
        end
    end
    local ids={}
    for id,node in pairs(defs) do
        local ok=node.root or connected[id]
        if node.locks then
            ok=true
            for _,lock in ipairs(node.locks) do
                if not open[lock] then ok=false;break end
            end
        end
        if ok and not node.infographic and not node.lock_open and updater:IsValidSkill(id)
            and not updater:IsActivated(id) then
            local candidate={[id]=true}
            for skill,on in pairs(active) do if on then candidate[skill]=true end end
            if updater.skilltree:ValidateCharacterData(prefab,candidate,updater:GetSkillXP()) then
                ids[#ids+1]=id
            end
        end
    end
    table.sort(ids)
    return ids
end

return function(G, command, notice, now)
    local player=G.ThePlayer
    local previous=player and player._jev_skill_preview
    if player then player._jev_skill_preview=nil end
    local updater=player and player.components and player.components.skilltreeupdater
    local tree=updater and updater.skilltree
    local prefab=player and player.prefab
    local defs=require("prefabs/skilltree_defs").SKILLTREE_DEFS[prefab]
    if not defs then return notice("当前角色没有技能树。") end
    if not player:IsValid() or player:HasTag("playerghost") or not tree or tree~=G.TheSkillTree
        or not tree.save_enabled or tree.skip_validation or updater.silent then
        return notice("请等当前角色存活且技能树同步完成后再试。")
    end
    local points=updater:GetAvailableSkillPoints()
    if points<1 then return notice("当前角色没有可用技能点。") end
    local ids=available(defs,updater,prefab)
    if command=="skill" then
        notice(prefab.." 剩余 "..points.." 点。输入 /buddy skill 技能ID 查看详情。")
        for _,id in ipairs(ids) do notice((defs[id].title or id).."  "..id) end
        if #ids==0 then notice("当前没有可解锁的技能。") end
        return
    end
    local confirm=command:match("^skill%s+learn%s+([%w_]+)$")
    local id=confirm or command:match("^skill%s+([%w_]+)$")
    local found=false
    for _,name in ipairs(ids) do if id==name then found=true;break end end
    if not found then return notice("该技能当前不可选。输入 /buddy skill 查看可用项。") end
    local name=defs[id].title or id
    if not confirm then
        player._jev_skill_preview={id=id,tree=tree,prefab=prefab,points=points,expires=now+90}
        notice(name.."  "..(defs[id].desc or id))
        return notice("将消耗 1 点并保存到角色资料。90 秒内确认请输入 /buddy skill learn "..id)
    end
    if not previous or previous.id~=id or previous.tree~=tree or previous.prefab~=prefab
        or previous.points~=points or previous.expires<now then
        return notice("请先预览 /buddy skill "..id)
    end
    updater:ActivateSkill(id)
    if not updater:IsActivated(id) or updater:GetAvailableSkillPoints()~=points-1 then
        return notice("未确认加点成功，请查看原版技能树。")
    end
    notice("本机已激活 "..name.."，剩余 "..(points-1).." 点。")
end
