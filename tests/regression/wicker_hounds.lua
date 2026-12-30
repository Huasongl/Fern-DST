package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local function yes() return true end
local function no() return false end
local scene={}
local G={GetTime=function()return 10 end,TheNet={GetIsServerOwner=yes},Ents={},
    EQUIPSLOTS={HEAD="head",HANDS="hands"},ACTIONS={ATTACK="attack"},BufferedAction=function(a,t) return {target=t} end,
    TheWorld={state={},Map={IsPassableAtPoint=yes,IsAboveGroundAtPoint=yes},Pathfinder={IsClear=yes}},
    TheSim={FindEntities=function() return scene end}}
local function unit(id,p,x,z)
    local e={GUID=id,prefab=p,HasTag=no,IsValid=yes,components={health={IsDead=no},combat={}},
        Transform={GetWorldPosition=function() return x,0,z end}}
    G.Ents[id]=e
    return e
end
local a=unit(1,"wickerbottom",0,0)
a.userid="local"
a._jev_companion_owner=a.userid
a._jev_companion_slot={host_manager=true,id="buddy2"}
a.GetDistanceSqToInst=function(_,t)local x,_,z=t.Transform:GetWorldPosition();return x*x+z*z end
local c=a.components
c.health.currenthealth=125
c.health.GetPercent=function()return c.health.currenthealth/125 end
c.combat={CanTarget=yes,IsAlly=no,SetTarget=function(self,t)self.target=t end,InCooldown=no}
a.GetBufferedAction=no
local pushed={}
c.locomotor={PushAction=function(_,q)pushed[#pushed+1]=q end}
local dog=unit(2,"hound",-3,0)
dog.components.combat.target=a
local inv={items={}}
c.inventory=inv
function inv:GetEquippedItem(slot) return self[slot] end
function inv:Equip(i) self[i.components.equippable.equipslot]=i end
function inv:FindItems(test)
    local out={}
    for _,i in ipairs(self.items)do if test(i) then out[#out+1]=i end end
    return out
end
function inv:FindItem(test)return self:FindItems(test)[1] end
local hat=unit(3,"footballhat",0,0)
hat.components.equippable={equipslot="head"}
hat.components.armor={GetPercent=function() return .8 end}
local bat=unit(4,"hambat",0,0)
bat.components.equippable={equipslot="hands"}
bat.components.weapon={damage=59.5}
inv.items={hat,bat}
local function cow(id,x,z)
    local v=unit(id,"beefalo",x,z)
    v.GetIsInMood=no
    v.components.domesticatable={IsDomesticated=no,GetDomestication=function()return 0 end}
    v.components.follower={GetLeader=no}
    v.components.rideable={IsSaddled=no,GetRider=no}
    return v
end
local u,v=cow(5,10,2),cow(6,10,4)
local events={}
local E=require("jev_companion_world").new(G,nil,nil,nil,function(k,t)events[k]=t end,{solo_wicker=true})
local r={buddy=a,player=a,is_self=true,host_return=true}
scene={u,v,dog}
local threats=E.threats(a,r)
assert(not E.guard_target(r,1))
local exit=E.escape_point(a,threats,{})
assert(exit and exit.herd and exit.x>10 and exit.z>0,"run beyond herd")
u.GetIsInMood=yes
assert(not E.escape_point(a,threats,{}).herd,"avoid agitated herd")
u.GetIsInMood=no
v.components.follower.leader=a
assert(not E.escape_point(a,threats,{}).herd,"exclude led cow")
v.components.follower.leader=nil
scene[4]=unit(7,"spiderden",15,4)
local safer=E.escape_point(a,threats,{})
assert(safer and not safer.herd and (safer.x-15)^2+(safer.z-4)^2>=169)
scene={dog}
assert(E.guard_target(r,2)==dog)
E.guard_fight(r,dog,2)
assert(inv.head==hat and inv.hands==bat and pushed[1].target==dog)
r.active={op="kite_to_landmark"}
assert(not E.guard_target(r,3))
r.active=nil
G.TheWorld.state.isnight=true
assert(not E.guard_target(r,4),"no stowing torch in darkness")
G.TheWorld.state.isnight=false
c.health.currenthealth=35
assert(not E.guard_target(r,5))
c.health.currenthealth=125
dog.prefab="firehound"
assert(not E.guard_target(r,6))
dog.prefab="hound"
inv.items={};inv.head=nil;inv.hands=nil
assert(not E.guard_target(r,7))
inv.items={bat}
assert(E.guard_target(r,8)==dog)
local two=unit(8,"hound",-3,1)
two.components.combat.target=a
scene={dog,two}
assert(not E.guard_target(r,9))
inv.items={hat,bat}
assert(E.guard_target(r,10)==dog)
local three=unit(9,"hound",-3,2)
three.components.combat.target=a
scene={dog,two,three}
assert(not E.guard_target(r,11))
local listened=0
function a:ListenForEvent(k,cb) listened=listened+1;self[k]=cb end
E.watch_combat(a);E.watch_combat(a)
a:attacked({attacker=dog,damageresolved=4,original_damage=20})
assert(listened==1 and events.buddy_hit.damage==4 and events.buddy_hit.raw_damage==20)
assert(events.buddy_hit.armor_left==.8 and events.buddy_hit.attacker=="hound")

-- Native hits, not command submissions, drive the bull's recovery window.
local bull=cow(101001,2,0)
scene={bull}
bull.components.health.maxhealth=1000
bull.components.health.currenthealth=1000
local cd=1
bull.components.combat.GetCooldown=function() return cd end
function bull:ListenForEvent(k,f) self[k]=f end
function bull:RemoveEventCallback(k,f) self[k]=nil end
function a:ClearBufferedAction()end
local moves=0
E.move=function() moves=moves+1 end
local A=require("jev_companion_actions").new(G,E)
local q={op="attack",args={target_guid=bull.GUID}}
assert(A.start(a,q,r))
A.progress(a,q,r)
assert(q.swings_since_dodge==0 and moves==0)
bull:attacked({attacker=a,damageresolved=34})
assert(q.swings_since_dodge==1)
A.progress(a,q,r)
assert(moves==0)
cd=.4
A.progress(a,q,r)
assert(moves==1 and q.kite_state=="dodge")
a:attacked({attacker=bull,damageresolved=7})
bull.Transform.GetWorldPosition=function() return 5,0,0 end
A.progress(a,q,r)
assert(events.buddy_dodge_end.hit_during_step and q.kite_state=="engage")
q.close_combat()

-- Directed movement must not mask emergency evasion while pinned.
do
    local t,px=0,0
    local kit=require("jev_nextgen_primitives").new(G,{
        now=function()return t end,position=function()return px,0 end,stop=function()end,move=yes})
    local q={op="kite_to_landmark",ng_kite_last_x=0,ng_kite_last_z=0,ng_kite_progress=0,
             ng_kite_deadline=15,ng_kite_x=16,ng_kite_z=0}
    t=1.4;px=1
    assert(kit.step(a,q,r)==nil)
    t=2
    assert(kit.step(a,q,r)==nil)
    t=3
    local result,reason=kit.step(a,q,r)
    assert(result=="failed" and reason=="kite_stalled")
end
do
    local tree=unit(81,"leif",1,0)
    scene={tree}
    local h={{prefab="leif",guid=81,targeting_buddy=true,x=1,z=0,radius=8}}
    local path=G.TheWorld.Pathfinder
    path.IsClear=function(_,ax,ay,az,x,_,z) return x>.1 and z>3 end
    a._jev_companion_terrain=nil
    local step=E.escape_point(a,h,{})
    assert(step and step.x>0 and step.z>3 and step.x^2<step.z^2,"leave via the slanted shore")
    local old=unit(9,"footballhat",0,0)
    old.components.armor={GetPercent=function() return .12 end}
    inv.head=old
    inv.items={hat}
    local esc={}
    E.track_tree(r,h,esc,12)
    assert(inv.head==hat and esc.tree.restarts==1)
    esc.tree.goal=step
    E.track_tree(r,h,esc,14)
    local other=E.escape_point(a,h,esc)
    assert(esc.tree.stalls==1 and other and (other.x-step.x)^2+(other.z-step.z)^2>=9)
    E.track_tree(r,h,{},17)
    assert(esc.tree.restarts==2)
    path.IsClear=function(_,ax,ay,az,x,_,z) return x>3 and math.abs(z)<.1 end
    assert(not E.escape_point(a,h,{}),"never route through the treeguard")
    path.IsClear=no
    assert(not E.escape_point(a,h,{}),"no route across impassable ground")
    path.IsClear=yes
end
