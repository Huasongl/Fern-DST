-- Skill spending requires local opt-in and stays on the host client.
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

local M={}
local sequence=0

local function ready(G,player,updater)
    local tree=updater and updater.skilltree
    return tree and tree==G.TheSkillTree and tree.save_enabled and not tree.skip_validation
        and not updater.silent and player:IsValid() and not player:HasTag("playerghost")
end

local function local_actor(G,obs,control)
    local p=G.ThePlayer
    if not p or not p._jev_skill_auto or not obs or not obs.host_manager
        or not control.enabled or control.mode~="autonomous" then return end
    local actor,stats=obs.buddy,obs.character_skills
    local u=p.components and p.components.skilltreeupdater
    -- Snapshot GUIDs belong to the server. Match the client by account instead.
    local owner=obs.owner
    if not owner or not owner.guid or not p.userid or p.userid=="" or owner.userid~=p.userid
        or not actor or actor.dead or actor.guid~=owner.guid or actor.prefab~=p.prefab
        or not stats or stats.prefab~=p.prefab or not ready(G,p,u)
        or stats.available~=u:GetAvailableSkillPoints() or stats.available<1 then return end
    local a=p._jev_skill_auto
    if a.prefab~=p.prefab or a.tree~=u.skilltree then return end
    return a,u
end

-- Only the local host client can offer its own profile. Do not modify the server snapshot.
function M.offer(G,obs,control,now)
    local a,u=local_actor(G,obs,control)
    if not a then return end
    local stats=obs.character_skills
    if not a.offer or a.token~=obs.token or a.revision~=control.revision or now>=a.expires
        or a.points~=stats.available then
        local defs=require("prefabs/skilltree_defs").SKILLTREE_DEFS[a.prefab]
        if not defs then return end
        local options={}
        for _,id in ipairs(available(defs,u,a.prefab)) do
            local node=defs[id]
            options[#options+1]={id=id,name=node.title or id,effect=node.desc or "",opens=node.connects}
        end
        sequence=sequence+1
        a.offer=tostring(G.ThePlayer.GUID).."-"..sequence
        a.options,a.token,a.revision=options,obs.token,control.revision
        a.points,a.expires=stats.available,now+90
    end
    if #a.options>0 then
        return {prefab=a.prefab,available=a.points,active=stats.active,offer=a.offer,options=a.options,
            guidance="按本角色常用打法和近期瓶颈比较技能效果与后续分支。温蒂看姐姐参战、指挥、药剂条件，女武神看装备、承伤和坐骑。无明确收益就留点。自主行动单与 tasks 同级可附 skill_choice={offer,id,reason}，照抄本次 offer 和一个可选 id，90字内说明收益。下次核实 active。"}
    end
end

function M.apply(G,obs,control,choice,notice,now)
    local a,u=local_actor(G,obs,control)
    if not a or type(choice)~="table" or not a.offer or choice.offer~=a.offer
        or a.token~=obs.token or a.revision~=control.revision or now>=a.expires
        or a.points~=u:GetAvailableSkillPoints() or type(choice.reason)~="string"
        or not choice.reason:match("%S") or #choice.reason>360 or choice.reason:find("%c") then return end
    local defs=require("prefabs/skilltree_defs").SKILLTREE_DEFS[a.prefab]
    local selected
    for _,v in ipairs(a.options) do if v.id==choice.id then selected=v end end
    if not selected then return end
    a.offer=nil
    for _,id in ipairs(available(defs,u,a.prefab)) do
        if id==selected.id then
            u:ActivateSkill(id)
            if u:IsActivated(id) and u:GetAvailableSkillPoints()==a.points-1 then
                notice("AI 已学 "..selected.name.."，剩 "..(a.points-1).." 点。"..choice.reason)
                return true
            end
            G.ThePlayer._jev_skill_auto=nil
            notice("加点未确认，已关闭自动加点，请检查原版技能树。")
            return
        end
    end
end

function M.command(G, command, notice, now)
    local player=G.ThePlayer
    local previous=player and player._jev_skill_preview
    if player then player._jev_skill_preview=nil end
    if player and command=="skill auto off" then
        player._jev_skill_auto=nil
        return notice("已关闭当前角色自动加点。")
    end
    local updater=player and player.components and player.components.skilltreeupdater
    local tree=updater and updater.skilltree
    local prefab=player and player.prefab
    local defs=require("prefabs/skilltree_defs").SKILLTREE_DEFS[prefab]
    if not defs then return notice("当前角色没有技能树。") end
    if not ready(G,player,updater) then
        return notice("请等当前角色存活且技能树同步完成后再试。")
    end
    local points=updater:GetAvailableSkillPoints()
    if points<1 then return notice("当前角色没有可用技能点。") end
    if command=="skill auto on" then
        player._jev_skill_auto={prefab=prefab,tree=tree}
        return notice("本次角色已允许自主模式下的房主 AI 逐点加点，结果会保存。/buddy skill auto off 关闭。")
    end
    if command~="skill" and player._jev_skill_auto then
        player._jev_skill_auto=nil
        notice("已切回手动加点。")
    end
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
return M
