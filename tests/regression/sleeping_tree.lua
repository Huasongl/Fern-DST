-- Outside the host's wake radius, LIGHT can report success without a flame.
package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local function yes() return true end
local function no() return false end
local now,sent,moves=0,0,0
local actor={prefab="winona",x=1,components={}}
local tree={prefab="evergreen",GUID=555,x=0,entity={},components={},IsValid=yes,HasTag=no}
local torch={prefab="torch",components={}}
local near={actor,tree}
local G={Ents={[555]=tree},TheSim={FindEntities=function(_,x,y,z,radius)
             return x*x+z*z<=radius*radius and near or {}
         end},
         EQUIPSLOTS={HANDS="hands"},ACTIONS={LIGHT={}}}
local E={now=function() return now end,valid_point=yes,stop=no,
         position=function(e) return e.x,0 end,distance=function(a,b) return math.abs(a.x-b.x) end,
         move=function(a,x,z) assert(x>=5.5 and z==0);moves=moves+1 end}
local action=require("jev_companion_actions").new(G,E)
local mode,ignite="sync",true
local function wake(t)
    t.components.burnable={IsBurning=function(self) return self.lit end}
end
function tree.entity:SetCanSleep(enabled)
    self.can_sleep=enabled
    if not enabled and mode=="sync" then wake(tree) end
end
function tree:OnEntityWake()
    assert(self.entity.can_sleep==false)
    if mode=="hook" then wake(self) end
end
function tree:DoTaskInTime(delay,fn)
    assert(delay==60)
    return {run=fn,Cancel=function(self) self.cancelled=true end}
end
actor.components.inventory={GetEquippedItem=function() return torch end}
function G.BufferedAction(a,t,op,item)
    assert(a==actor and t==tree and op==G.ACTIONS.LIGHT and item==torch)
    return {AddSuccessAction=function(self,fn) self.success=fn end}
end
actor.components.locomotor={PushAction=function(_,act)
    sent=sent+1
    assert(tree.components.burnable and tree.entity.can_sleep==false)
    tree.components.burnable.lit=ignite
    act.success()
end}
local function start(kind)
    mode=kind
    tree.components.burnable=nil
    local q={op="ignite_tree",args={tree_guid=555}}
    assert(action.start(actor,q,{}))
    return q
end
local function result(q,status,reason)
    local state,why=action.progress(actor,q,{})
    assert(state==status and why==reason,tostring(state).."/"..tostring(why))
end
for _,kind in ipairs({"sync","hook","delayed"}) do
    local before,prev_moves=sent,moves
    actor.x=1
    local q=start(kind)
    if kind=="delayed" then
        now=now+.3
        result(q,nil,nil)
        assert(sent==before)
        wake(tree)
        result(q,nil,nil)
    end
    assert(sent==before+1 and q.native_succeeded)
    result(q,nil,nil)
    assert(moves==prev_moves+1 and q.retreat_dest.x>=11)
    actor.x=5.5
    result(q,nil,nil)
    assert(moves==prev_moves+2)
    actor.x=11
    result(q,"completed","tree_ignited")
    assert(tree.entity.can_sleep==false)
    tree._jev_ignite_sleep_task.run(tree)
    assert(tree.entity.can_sleep and not tree._jev_ignite_sleep_task)
end
local q=start("missing")
local old=tree._jev_ignite_sleep_task
now=now+1.1
result(q,"failed","tree_not_burnable")
assert(sent==3)
q=start("delayed")
assert(old.cancelled and old~=tree._jev_ignite_sleep_task)
wake(tree)
near[3]={x=2,IsValid=yes,HasTag=function(_,tag) return tag=="player" end}
result(q,"failed","tree_not_isolated")
assert(sent==3)
near[3]=nil
ignite=false
q=start("sync")
result(q,nil,nil)
now=now+.7
result(q,"failed","tree_did_not_ignite")
q=start("sync")
tree.components.burnable.IsSmoldering=yes
result(q,"failed","tree_did_not_ignite")
ignite=true
actor.x=1
q=start("sync")
result(q,nil,nil)
now=now+4.1
result(q,"failed","retreat_failed")
