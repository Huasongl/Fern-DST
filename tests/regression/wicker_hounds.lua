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

-- Day seven: a farmer carrying only tools can defend an open return path.
do
    local axe=unit(71,"axe",0,0)
    axe.components.equippable={equipslot="hands"}
    local uses=10
    axe.components.finiteuses={GetUses=function()return uses end}
    local oldhead,oldhands,olditems=inv.head,inv.hands,inv.items
    local move,clear=E.move,a.ClearBufferedAction
    local steps=0
    E.move=function(_,x,z) assert(x>0 and x*x+z*z<7);steps=steps+1 end
    a.ClearBufferedAction=yes
    local host={buddy=a,player=a,is_self=true,host_return=true}
    inv.head,inv.hands,inv.items=nil,nil,{axe}
    c.hunger={current=81}
    G.TheWorld.state.isday=true
    scene={dog}
    dog.sg={HasStateTag=yes}
    assert(E.guard_target(host,40)==dog and host.dog_step,"dodge a single bite")
    E.guard_fight(host,dog,40)
    E.guard_fight(host,E.guard_target(host,40.1),40.1)
    assert(steps==1 and not inv.hands,"do not swing or spam steps during windup")
    dog.sg=nil
    assert(E.guard_target(host,40.6)==dog and not host.dog_step)
    E.guard_fight(host,dog,40.6)
    assert(inv.hands==axe and pushed[#pushed].target==dog,"equip and counter after the bite")
    scene={dog,two}
    assert(not E.guard_target(host,41),"a second attacker cancels the unarmored option")
    scene={dog}
    dog.prefab="icehound"
    assert(not E.guard_target(host,42),"not for special hounds")
    dog.prefab="hound"
    c.health.currenthealth=85
    assert(not E.guard_target(host,43),"low health")
    c.health.currenthealth=125
    c.hunger.current=10
    assert(not E.guard_target(host,44),"low hunger")
    c.hunger.current=81
    G.TheWorld.Pathfinder.IsClear=no
    assert(not E.guard_target(host,45),"no retreat lane")
    G.TheWorld.Pathfinder.IsClear=yes
    uses=0
    assert(not E.guard_target(host,46),"broken tool")
    uses=10
    G.TheWorld.state.isnight=true
    assert(not E.guard_target(host,47),"night")
    G.TheWorld.state.isnight=false
    dog.components.combat.target=nil
    assert(not E.guard_target(host,48),"passing dog")
    dog.components.combat.target=a
    local peer={buddy=a,portal_auto=true,player={userid="local"}}
    a.prefab="wilson"
    assert(E.guard_target(peer,49)==dog,"same option for a companion")
    -- A still-targeted dog just outside melee range should close the gap
    -- itself. Neither an unprovoked chase nor a stalled hold is useful.
    local far=unit(72,"hound",-9,0)
    far.components.combat.target=a
    scene={far}
    local escape={threat_prefab="hound",destination="herd:5:6"}
    peer.escape=escape
    assert(not E.guard_target(peer,50),"keep a herd diversion")
    escape.destination="hound_trap:23"
    assert(not E.guard_target(peer,51),"keep a trap diversion")
    escape.destination="escape:1"
    local oldstop=E.stop
    local halted=0
    E.stop=function() halted=halted+1 end
    local before=#pushed
    inv.hands=nil
    assert(E.guard_target(peer,52)==far and peer.hold_dog==far)
    peer.escape=nil
    E.guard_fight(peer,far,52)
    assert(halted==1 and #pushed==before and inv.hands==axe,"arm without chasing")
    assert(E.guard_target(peer,52.4)==far and peer.hold_dog==far)
    far.components.combat.target=u
    assert(not E.guard_target(peer,52.5),"do not pull the dog back from cattle")
    far.components.combat.target=a
    far.Transform=dog.Transform
    assert(E.guard_target(peer,52.8)==far and not peer.hold_dog)
    E.guard_fight(peer,far,52.8)
    assert(pushed[#pushed].target==far,"fight on contact")
    far.Transform={GetWorldPosition=function()return -8,0,0 end}
    assert(not E.guard_target(peer,53.6),"bound stationary wait")
    peer.escape=escape
    peer.guard_enemy=nil
    assert(not E.guard_target(peer,54),"do not restart immediately")
    scene={far,two}
    assert(not E.guard_target(peer,58),"do not wait in a pack")
    scene={far}
    far.prefab="firehound"
    assert(not E.guard_target(peer,59),"never wait on fire hounds")
    far.prefab="hound"
    G.TheWorld.Pathfinder.IsClear=no
    assert(not E.guard_target(peer,60),"do not wait against a wall")
    G.TheWorld.Pathfinder.IsClear=yes
    E.stop=oldstop
    a.prefab="wickerbottom"
    inv.head,inv.hands,inv.items=oldhead,oldhands,olditems
    E.move,a.ClearBufferedAction=move,clear
    c.hunger=nil
    G.TheWorld.state.isday=nil
end

-- Match the ordinary hound detection radius before the first escape tick.
do
    local saved={prefab=a.prefab,owner=a.userid,inv=c.inventory,hunger=c.hunger,
                 stop=E.stop,sim=G.TheSim.FindEntities,day=G.TheWorld.state.isday}
    local target=unit(104766,"hound",-23,0)
    target.components.combat.target=a
    scene={target}
    function G.TheSim:FindEntities(x,y,z,radius)
        local out={}
        for _,e in ipairs(scene) do
            if a:GetDistanceSqToInst(e)<=radius*radius then out[#out+1]=e end
        end
        return out
    end
    local spear=unit(117929,"spear_wathgrithr",0,0)
    spear.components.equippable={equipslot="hands"}
    local helmet=unit(117931,"wathgrithrhat",0,0)
    helmet.components.equippable={equipslot="head"}
    helmet.components.armor={GetPercent=function()return .98476 end}
    local kit=setmetatable({items={spear,helmet}}, {__index=inv})
    kit.hands,kit.head=false,false
    c.inventory=kit
    c.hunger={current=19.84}
    G.TheWorld.state.isday=true
    E.stop=function()end
    local function at(d)
        target.Transform={GetWorldPosition=function()return -d,0,0 end}
    end
    local function test_role(role,host)
        a.prefab=role
        a.userid=host and "local" or nil
        local record={buddy=a,player=host and a or {userid="local"},is_self=host,
                      host_return=host,portal_auto=not host}
        local prev=#pushed
        kit.hands,kit.head=false,false
        at(24)
        assert(E.guard_target(record,80)==target and record.hold_dog==target,role.." at 24")
        E.guard_fight(record,target,80)
        assert(#pushed==prev and kit.head==helmet and kit.hands==spear,"prepare without chasing")
        for i,d in ipairs({19,14,11.64,9}) do
            at(d)
            assert(E.guard_target(record,80+i*.55)==target and record.hold_dog==target,"closing dog")
        end
        at(4)
        assert(E.guard_target(record,82.6)==target and not record.hold_dog)
        E.guard_fight(record,target,82.6)
        assert(#pushed==prev+1 and pushed[#pushed].target==target)
    end
    test_role("wickerbottom",true)
    for _,role in ipairs({"wathgrithr","wickerbottom","wendy","wilson"}) do test_role(role,false) end
    local function peer() return {buddy=a,player={userid="local"},portal_auto=true} end
    at(24.1)
    assert(not E.guard_target(peer(),85),"outside perception")
    at(19)
    local parked=peer()
    assert(E.guard_target(parked,86)==target)
    E.guard_fight(parked,target,86)
    assert(not E.guard_target(parked,87.6),"no endless wait when distance does not shrink")
    assert(not E.guard_target(parked,88),"back off on stalled approach")
    local other=unit(105,"hound",12,0)
    other.components.combat.target=a
    scene={target,other}
    assert(not E.guard_target(peer(),90),"no stand between two dogs")
    scene={target}
    target.components.combat.target=u
    assert(not E.guard_target(peer(),91),"leave redirected enemy alone")
    target.components.combat.target=a
    local manual=peer()
    manual.portal_auto=false
    assert(not E.guard_target(manual,92),"do not control a manual actor")
    local busy=peer()
    busy.active={op="eat"}
    assert(not E.guard_target(busy,93),"do not take over a meal")
    c.hunger.current=4
    assert(not E.guard_target(peer(),94),"starving")
    c.hunger.current=21
    kit.hands=false
    kit.Equip=no
    assert(not E.guard_target(peer(),95),"do not wait with a failed weapon equip")
    assert(events.guard_hound_decision.reason=="weapon_failed")
    kit.Equip=nil
    local converging=peer()
    assert(E.guard_target(converging,96)==target)
    E.guard_fight(converging,target,96)
    scene={target,other}
    assert(not E.guard_target(converging,96.2),"break hold when flanked")
    scene={target}
    local capped=peer()
    for i=0,3 do
        at(23-2*i)
        assert(E.guard_target(capped,100+i)==target)
        E.guard_fight(capped,target,100+i)
    end
    at(15)
    assert(not E.guard_target(capped,104.1),"even a slow approach has a deadline")
    assert(events.guard_hound_decision.reason=="approach_stalled")
    assert(events.guard_hound_decision.distance==15)
    -- The escort fallback must not pull a dog off cattle even with a fed guard.
    a.prefab="wathgrithr"
    local fed=peer()
    c.hunger.current,c.hunger.max=90,120
    a._jev_guard_fed=true
    a._jev_guard_pot=unit(229,"cookpot",0,0).GUID
    G.Ents[229].components.stewer={}
    assert(E.guard_target(fed,110)==target)
    E.guard_fight(fed,target,110)
    target.components.combat.target=u
    assert(not E.guard_target(fed,110.1))
    fed.guard_enemy=nil
    assert(not E.guard_target(fed,110.5),"no second intercept after redirection")
    a._jev_guard_fed,a._jev_guard_pot=nil,nil
    G.TheWorld.state.isday=saved.day
    E.stop,G.TheSim.FindEntities=saved.stop,saved.sim
    c.inventory,c.hunger=saved.inv,saved.hunger
    a.prefab,a.userid=saved.prefab,saved.owner
end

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
