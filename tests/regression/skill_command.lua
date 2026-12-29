local skills=require("jev_skill_command")
local cmd=skills.command
local unlock=false
local defs={
    root={title="初始",root=true,connects={"next"}},
    next={title="需前置"},
    gate={lock_open=function() return unlock end},
    locked={locks={"gate"}},
    art={root=true,infographic=true},
    invalid={root=true},
}
package.loaded["prefabs/skilltree_defs"]={SKILLTREE_DEFS={wendy=defs}}
local points,active,calls=2,{},0
local tree={save_enabled=true}
function tree:ValidateCharacterData(role,skills,xp)
    return role=="wendy" and xp==20 and not skills.invalid and (not skills.next or skills.root)
end
local u={skilltree=tree}
function u:GetAvailableSkillPoints() return points end
function u:GetSkillXP() return 20 end
function u:GetActivatedSkills() return active end
function u:IsValidSkill(id) return defs[id]~=nil end
function u:IsActivated(id) return active[id] end
function u:ActivateSkill(id)
    calls=calls+1
    if self.fail then return end
    active[id]=true
    points=points-1
end
local player={prefab="wendy",components={skilltreeupdater=u},IsValid=function() return true end,HasTag=function() return false end}
local g={TheSkillTree=tree,ThePlayer=player}
local function run(s,t)
    local out={}
    cmd(g,s,function(v) out[#out+1]=v end,t or 10)
    return table.concat(out," ")
end
local options=run("skill")
assert(options:find("root") and not options:find("next") and not options:find("locked"))
assert(not options:find("art") and not options:find("invalid"))
run("skill learn root")
run("skill root");run("skill learn root",101)
run("skill root");run("skill learn next")
run("skill root");points=1;run("skill learn root");points=2
run("skill root");player.prefab="other";run("skill learn root");player.prefab="wendy"
tree.save_enabled=false;run("skill root");tree.save_enabled=true;run("skill learn root")
tree.skip_validation=true;run("skill root");tree.skip_validation=false;run("skill learn root")
assert(calls==0 and points==2 and not next(active))
run("skill root");assert(run("skill learn root"):find("本机已激活"))
run("skill learn root")
assert(calls==1 and points==1 and run("skill"):find("next"))
unlock=true;run("skill locked");unlock=false;run("skill learn locked")
assert(calls==1)
u.fail=true;run("skill next");assert(run("skill learn next"):find("未确认"))
u.fail=false;run("skill learn next");assert(calls==2)
run("skill next");run("skill learn next")
assert(points==0 and run("skill"):find("没有可用"))
-- Explicit delegation applies only to the host's own live autonomous session.
points,active,calls=2,{},0
player.GUID=3021;player.userid="local"
local obs={host_manager=true,owner={guid=21,userid="local"},buddy={guid=21,prefab="wendy"},character_skills={prefab="wendy",available=2},token="a"}
local ctl={mode="autonomous",enabled=true,revision=1}
local function offer() return skills.offer(g,obs,ctl,20) end
local function apply(k,at)
    return skills.apply(g,obs,ctl,{offer=k,id="root",reason="测试"},function() end,at or 21)
end
assert(not offer())
run("skill auto on")
obs.buddy.guid=22;assert(not offer());obs.buddy.guid=21
obs.owner.userid="another";assert(not offer());obs.owner.userid="local"
ctl.mode="instruction";assert(not offer());ctl.mode="autonomous"
local token=offer().offer
assert(token==offer().offer and offer().options[1].id=="root")
assert(not apply(token,112) and not apply("other"))
ctl.revision=2;assert(not apply(token))
local second=offer().offer
run("skill auto off");assert(not apply(second))
run("skill auto on");token=offer().offer
assert(calls==0 and apply(token) and calls==1 and not apply(token))
assert(not offer())
obs.character_skills.available=1
assert(offer().options[1].id=="next")
run("skill next");assert(not offer())
