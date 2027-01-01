-- Run from the project root with Lua 5.1. Exercise the actual mod decisions.
package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local function yes() return true end
local function no() return false end
local nearby={}
local G={EQUIPSLOTS={HEAD="head",HANDS="hands"},TheWorld={state={isnight=true}},
    TheSim={FindEntities=function() return nearby end},ACTIONS={COOK="COOK",EAT="EAT",ATTACK="ATTACK"},Ents={}}
local E=require("jev_companion_world").new(G)
local function item(p,id)
    return {prefab=p,GUID=id,IsValid=yes,HasTag=no,components={equippable={}}}
end
local torch,pick,spear=item("torch",1),item("pickaxe",2),item("spear_wathgrithr",3)
local inv={hands=torch,items={pick,torch},IsFull=no}
function inv:GetEquippedItem(slot) return self[slot] end
function inv:FindItems(test)
    local result={}
    for _,v in ipairs(self.items) do if test(v) then result[#result+1]=v end end
    return result
end
function inv:FindItem(test) return self:FindItems(test)[1] end
function inv:Equip(it) if not self.fail then self.hands=it end end
local a=item("wathgrithr",5)
local r={buddy=a,portal_auto=true,transfer_order={},transfer_totals={}}
a.Transform={GetWorldPosition=function() return 0,0,0 end}
a.GetDistanceSqToInst=function() return 4 end
a.GetBufferedAction=no
local c=a.components
c.health={IsDead=no}
c.hunger={current=1}
c.eater={CanEat=yes,PrefersToEat=yes}
c.inventory=inv
c.combat={InCooldown=no,SetTarget=function(self,t) self.target=t end}
local pushed={}
c.locomotor={PushAction=function(_,act) pushed[#pushed+1]=act end}
function G.BufferedAction(actor,target,action,it)
    local act={action=action,item=it,success={}}
    function act:AddSuccessAction(cb) table.insert(self.success,cb) end
    function act:finish() for _,cb in ipairs(self.success) do cb() end end
    return act
end
do
    local storage=require("jev_companion_storage")
    local saved=storage.stow
    local attempts,awake=0,0
    storage.stow=function(actor,t)
        assert(t==torch and actor==a)
        inv.hands=nil
        attempts=attempts+1
        return true
    end
    torch.fires={{IsValid=yes,entity={SetCanSleep=function(_,v) assert(not v) awake=awake+1 end}}}
    E.watch_torch(a)
    assert(awake==1,"restored torch light is kept awake")
    local state={buddy=a}
    a.LightWatcher={IsInLight=no}
    for _,tick in ipairs({0,0.4,0.8,1.2,2}) do E.darkness_reflex(a,tick,state) end
    assert(attempts==1 and inv.hands==torch,"one relight of the same torch")
    a.LightWatcher.IsInLight=yes
    E.darkness_reflex(a,3,state)
    assert(not state._dark_torch)
    storage.stow=saved
    a.LightWatcher=nil
    torch.fires=nil
end
local hound=item("hound",6)
E.guard_fight(r,hound,1)
assert(inv.hands==torch and #pushed==1,"keep only light")
local pit=item("campfire",7)
pit.Transform={GetWorldPosition=function() return 2,0,0 end}
pit.components.fueled={GetPercent=function() return .8 end,IsEmpty=no}
pit.components.cooker={CanCook=yes}
nearby={pit}
E.guard_fight(r,hound,2)
assert(inv.hands==pick and #pushed==2,"equip fallback near fire")
inv.items[3]=spear
inv.fail=true
E.guard_fight(r,hound,3)
assert(#pushed==2,"do not swing before equip confirmation")
inv.fail=false
E.guard_fight(r,hound,4)
assert(inv.hands==spear and #pushed==3,"prefer battle spear")
-- Successful builds may be absent from the broad scan. Still require a live cooker.
nearby={}
local A=require("jev_companion_actions").new(G,E)
local meat=item("froglegs",8)
meat.components.edible={}
inv.items={meat}
local q={op="eat",args={prefab="froglegs",total_count=1,task_key=string.rep("a",32),roast_nearby=true}}
local ok,reason=A.start(a,q,r)
assert(not ok and reason=="need_lit_fire",tostring(reason))
-- A teammate handed us fresh small meat away from the fire while starving.
do
    local snack=item("smallmeat",88)
    snack.components.edible={GetHunger=function() return 12.5 end,GetHealth=function() return 0 end}
    snack.components.perishable={IsFresh=no}
    inv.items={snack}
    c.hunger.current=0
    local job={op="eat",args={prefab="smallmeat",total_count=1,task_key="starving",roast_nearby=true}}
    assert(not A.start(a,job,r),"never relax freshness")
    snack.components.perishable.IsFresh=yes
    assert(A.start(a,job,r))
    local bite=pushed[#pushed]
    assert(bite.action=="EAT" and bite.validfn())
    c.hunger.current=1
    assert(not bite.validfn(),"cancel emergency if fed before eating")
    c.hunger.current=0
    assert(bite.validfn())
    c.hunger.current=12.5
    bite:finish()
    assert(job.receipt.count==1)
    local replay={op="eat",args=job.args}
    assert(A.start(a,replay,r) and pushed[#pushed]==bite)
    -- Day six. A failed field fire should not force another long detour.
    local early={op="eat",args={prefab="smallmeat",total_count=1,task_key="day6bite",roast_nearby=true}}
    c.hunger.current,c.hunger.max=18,120
    c.sanity={current=57,max=120}
    c.eater.sanityabsorption=1
    snack.components.edible.GetSanity=function() return -10 end
    assert(A.start(a,early,r))
    local guarded=pushed[#pushed]
    assert(guarded.action=="EAT" and guarded.validfn())
    c.hunger.current=18.1
    assert(not guarded.validfn())
    c.hunger.current=16.3
    c.sanity.current=45
    assert(not guarded.validfn())
    c.sanity.current=57
    snack.components.perishable.IsFresh=no
    assert(not guarded.validfn())
    snack.components.perishable.IsFresh=yes
    a.prefab="wendy"
    assert(not guarded.validfn())
    a.prefab="wathgrithr"
    assert(guarded.validfn())
    c.sanity,c.hunger.max,c.eater.sanityabsorption=nil,nil,nil
    c.hunger.current=1
    inv.items={meat}
end
a._jev_cooking_fire=7
G.Ents[7]=pit
inv.IsFull=yes
inv.GetItemSlot=function(_,obj) if obj==meat then return 3 end end
local amount=2
meat.components.stackable={StackSize=function() return amount end}
ok,reason=A.start(a,q,r)
assert(not ok and reason=="inventory_full",tostring(reason))
amount=1
assert(A.start(a,q,r))
local cook=pushed[#pushed]
assert(cook.action=="COOK" and cook.validfn())
amount=2
assert(not cook.validfn())
amount=1
inv.IsFull=no
inv.GetItemSlot=nil
meat.components.stackable=nil
cook:finish()
meat.prefab="froglegs_cooked"
A.progress(a,q,r)
A.progress(a,q,r)
local eat=pushed[#pushed]
assert(eat.action=="EAT" and eat.item.prefab=="froglegs_cooked" and eat.validfn())
c.hunger.current=13.5
eat:finish()
local status,why=A.progress(a,q,r)
assert(status=="completed" and why=="food_eaten" and q.receipt.count==1,"one confirmed meal")
assert(not a._jev_guard_fed,"roasting a frog leg does not establish pot meals")
do
    r.guard_enemy=nil  -- prior guard_fight fixture left a hound selected
    local enemy=item("knight",25)
    enemy.components.health={IsDead=no}
    enemy.components.combat={target=a}
    enemy.Transform={GetWorldPosition=function() return 4,0,0 end}
    a._jev_companion_owner="test"
    c.combat.CanTarget=yes
    c.hunger.max=120
    c.hunger.current=80
    c.health.GetPercent=function() return .93 end
    nearby={enemy}
    assert(not E.guard_target(r,10) and #E.threats(a,r)==1,"knight remains visible to evade")
    do
        local shadow=item("crawlinghorror",26)
        shadow.components.combat={target=a}
        local distance=22
        shadow.Transform={GetWorldPosition=function() return distance,0,0 end}
        nearby={shadow}
        assert(#E.threats(a,r)==1,"planning must still see the pursuer")
        assert(#E.threats(a,r,true)==0,"a far crawler must not interrupt farming")
        distance=7
        assert(#E.threats(a,r,true)==1,"close crawler forces retreat")
        distance=10
        assert(#E.threats(a,r,true)==0 and #E.threats(a,{escape={}},true)==1,"escape hysteresis")
        distance=13
        assert(#E.threats(a,{escape={}},true)==0,"release after gaining space")
        shadow.prefab="terrorbeak"
        assert(#E.threats(a,r,true)==1,"faster shadows keep their original response")
        shadow.prefab="crawlinghorror"
        nearby={shadow,enemy}
        assert(#E.threats(a,r,true)==1,"other enemies still force retreat")
        nearby={enemy}
    end
    local helmet=item("wathgrithrhat",26)
    helmet.components.armor={GetPercent=function() return .9 end}
    local meal=item("meatballs",27)
    meal.components.edible={}
    inv.items={meal,helmet,spear}
    local pot=item("cookpot",28)
    do
        local old_target,old_distance=E.place_target,E.distance
        E.place_target=function() return pot end
        E.distance=function() return 1 end
        local dish={IsDone=yes,product="ratatouille",calls=0}
        function dish:Harvest(actor)
            self.calls=self.calls+1
            if self.receive then table.insert(inv.items,item(self.product,29)) end
            return true
        end
        pot.components.stewer=dish
        local q={op="harvest_meal",args={building_id="building:28",product="meatballs"}}
        assert(select(2,A.start(a,q,r))=="meal_product_mismatch" and dish.calls==0)
        dish.product="meatballs"
        inv.IsFull=yes
        assert(select(2,A.start(a,q,r))=="inventory_full" and dish.calls==0)
        inv.GetOverflowContainer=function() return {IsFull=no} end
        assert(select(2,A.start(a,q,r))=="meal_not_in_inventory")
        dish.receive=true
        assert(A.start(a,q,r))
        assert(select(2,A.progress(a,q,r))=="meal_harvested:meatballs")
        table.remove(inv.items)
        inv.IsFull=no;inv.GetOverflowContainer=nil
        E.place_target,E.distance=old_target,old_distance
    end
    pot.components.stewer={IsDone=no,IsCooking=no}
    G.Ents[28]=pot
    local choices=A.camp_work(a,{pot}).meals
    local garlic_meatballs=false
    for _,option in ipairs(choices) do
        if table.concat(option.ingredients,",")=="garlic,garlic,green_cap,monstermeat" then
            assert(option.product=="meatballs" and option.cook_seconds==15)
            garlic_meatballs=true
        end
    end
    assert(garlic_meatballs,"the planner can use harvested garlic to finish the pot")
    nearby={hound}
    hound.components.combat={}
    hound.components.health={IsDead=no}
    assert(not E.guard_target(r,11),"having a pot and gear alone is not enough")
    local job={op="eat",args={prefab="meatballs",total_count=1,task_key="guardmeal"}}
    assert(A.start(a,job,r))
    assert(not E.guard_target(r,12),"a queued meal does not count")
    c.hunger.current=115
    pushed[#pushed]:finish()
    assert(E.guard_target(r,13)==hound,"fed equipped guard can defend")
    c.health.GetPercent=function() return .25 end
    assert(not E.guard_target(r,14),"recently revived")
    c.health.GetPercent=function() return .9 end
    c.hunger.current=30
    assert(not E.guard_target(r,15),"hungry")
    c.hunger.current=90
    inv.items={spear}
    assert(not E.guard_target(r,16),"no helmet")
    inv.items={helmet,spear}
    nearby={enemy}
    assert(not E.guard_target(r,17) and #E.threats(a,r)==1,"self pursuit goes to evasion")
    nearby={hound}
    G.Ents[28]=nil
    assert(not E.guard_target(r,18),"lost pot")
    a._jev_guard_fed=nil
    a._jev_guard_pot=nil
    a._jev_companion_owner=nil
    inv.items={meat}
end
print("guard and meal checks passed")
nearby={pit}
local scanned=A.fire_scan(a,{},15)
local heat=A.refueling(a,A.fire_scan(a,scanned,15))
assert(#heat.targets==1 and heat.targets[1].lit and heat.targets[1].x==2)
local gate=item("multiplayer_portal",15)
gate.Transform={GetWorldPosition=function() return 3.01,0,0 end}
G.Ents[15]=gate
E.now=function() return 5 end
a.userid="test"
a._jev_companion_owner=a.userid
local managed={host_return=true,portal_auto=false}
assert(not E.home_portal(a,a,managed,{gate},false,true))
assert(not E.home_portal(a,a,managed,{},true,false))
local portal=E.home_portal(a,a,managed,{gate},true,false)
local places=require("jev_companion_places").new(G,E)
local view=places.snapshot(a,{},portal)
assert(view.home.arrived and view.buildings[1].arrived,"host arrival must match native distance")
assert(not places.snapshot(a,{},nil).home.arrived,"out of sight cannot confirm arrival")
print("fire telemetry and host portal checks passed")

-- Reproduce the solo host binding, including the internal is_self flag.
G.ThePlayer=a
G.TheNet={GetIsHosting=yes}
a.prefab="wendy"
a._jev_companion_slot={id="buddy1",host_manager=true}
local host={player=a,buddy=a,is_self=true,host_return=true}
local H=require("jev_companion_world").new(G,nil,nil,nil,nil,{host_wendy=true})
local B=require("jev_companion_actions").new(G,H)
local function request(key)
    return {op="eat",args={prefab="froglegs",total_count=1,task_key=key,roast_nearby=true}}
end
meat.prefab="froglegs"
nearby={}
a._jev_cooking_fire=nil
for i=1,200 do
    local ok,reason=B.start(a,request("cold"..i),host)
    assert(not ok and reason=="need_lit_fire")
end
assert(not next(host.transfer_totals) and #host.transfer_order==0)
a._jev_cooking_fire=7
host.host_return=false
assert(not B.start(a,request("manual"),host))
host.host_return=true
host.lease_expired=true
assert(not B.start(a,request("expired"),host))
host.lease_expired=false
for i=1,256 do
    local job=request("meal"..i)
    meat.prefab="froglegs"
    c.hunger.current=1
    assert(B.start(a,job,host))
    local roast=pushed[#pushed]
    assert(roast.action=="COOK" and roast.validfn())
    roast:finish()
    meat.prefab="froglegs_cooked"
    B.progress(a,job,host)
    B.progress(a,job,host)
    local meal=pushed[#pushed]
    assert(meal.action=="EAT" and meal.item.prefab=="froglegs_cooked" and meal.validfn())
    c.hunger.current=13.5
    meal:finish()
    assert(B.progress(a,job,host)=="completed")
end
assert(#host.transfer_order==32 and host.transfer_order[32]=="meal256")
local before=#pushed
local replay=request("meal1")
assert(B.start(a,replay,host) and replay.eat_complete and #pushed==before)
assert(#host.transfer_order==32 and host.transfer_order[32]=="meal1")
local storage=require("jev_companion_storage")
local wrong,why=storage.item_receipt(host,replay.args,"refuel")
assert(not wrong and why=="transfer_identity_changed")
local fuel={args={prefab="log",task_key="light",total_count=2}}
fuel.receipt=assert(storage.item_receipt(host,fuel.args,"refuel"))
storage.record_items(host,fuel,1)
assert(storage.item_receipt(host,fuel.args,"refuel").count==1)
print("solo cooking, long-session receipts and replay checks passed")

-- Day 6 leafy meat and day 8 monster meat. Check the real product names.
local function optional_meal(raw,cooked,lit)
    nearby={}
    local job=request(raw..(lit and "hot" or "cold"))
    job.args.prefab=raw
    meat.prefab=raw
    a._jev_cooking_fire=lit and 7 or nil
    c.hunger.current=0
    if not lit and raw=="monstermeat" then
        local before=#pushed
        local ok,reason=B.start(a,job,host)
        assert(not ok and reason=="need_lit_fire" and before==#pushed)
        return
    end
    assert(B.start(a,job,host))
    if lit then
        local cook=pushed[#pushed]
        assert(cook.action=="COOK" and cook.validfn())
        cook:finish()
        meat.prefab=cooked
        B.progress(a,job,host)
        B.progress(a,job,host)
    end
    local meal=pushed[#pushed]
    assert(meal.action=="EAT" and meal.validfn(),tostring(lit)..":"..tostring(meal.action))
    c.hunger.current=12.5
    meal:finish()
    local status,reason,receipt=B.progress(a,job,host)
    assert(status=="completed" and reason=="food_eaten" and receipt.eaten_prefab==meat.prefab)
end
for _,lit in ipairs({true,false}) do
    optional_meal("plantmeat","plantmeat_cooked",lit)
    optional_meal("monstermeat","cookedmonstermeat",lit)
end
meat.prefab="froglegs"
a._jev_cooking_fire=7

-- Wendy guards against attackers, with extra options for a helmet and sister.
local w=item("wendy",50)
w._jev_companion_slot={id="buddy1",host_manager=true}
w.Transform=a.Transform
w.GetDistanceSqToInst=function() return 4 end
w.GetBufferedAction=no
local wr={buddy=w,is_self=true,host_return=true,player=w}
local wc=w.components
wc.health={IsDead=no,currenthealth=120,GetPercent=function() return .8 end}
wc.hunger={current=100}
wc.inventory=inv
wc.combat={InCooldown=no,SetTarget=c.combat.SetTarget,CanTarget=yes,IsAlly=no}
wc.locomotor=c.locomotor
local regular=item("spear",33)
inv.items={pick,torch,regular}
inv.hands=pick
local function dog(id)
    local d=item("hound",id)
    G.Ents[id]=d
    d.components.health={IsDead=no}
    d.components.combat={target=w}
    d.Transform={GetWorldPosition=function() return 2,0,0 end}
    return d
end
local d=dog(60)
nearby={d}
E.is_host_manager=yes
G.TheWorld.state.isnight=false
assert(E.guard_target(wr,20)==d)
E.guard_fight(wr,d,20)
assert(inv.hands==regular and pushed[#pushed].action=="ATTACK")
nearby[2]=dog(61)
assert(not E.guard_target(wr,21),"group")
nearby[2]=nil
wc.health.currenthealth=40
assert(not E.guard_target(wr,22),"low health")
wc.health.currenthealth=120
inv.hands=torch
G.TheWorld.state.isnight=true
assert(not E.guard_target(wr,23),"only torch")
G.TheWorld.state.isnight=false
d.components.combat.target=nil
assert(not E.guard_target(wr,24),"passing hound")
d.components.combat.target=w
inv.items={pick}
assert(not E.guard_target(wr,25),"no spear")
do
    local hat=item("footballhat",71)
    local durability=.7
    hat.components.armor={GetPercent=function() return durability end}
    inv.head=hat
    local axe=item("axe",72)
    inv.items={axe,torch}
    assert(E.guard_target(wr,27)==d,"helmet and axe")
    E.guard_fight(wr,d,27)
    assert(inv.hands==axe and pushed[#pushed].action=="ATTACK")
    durability=0
    assert(not E.guard_target(wr,27.1),"broken helmet")
    durability=.7
    nearby[2]=dog(62)
    assert(not E.guard_target(wr,28),"group needs sister")
    local sis=item("abigail",73)
    sis._playerlink=w
    sis.components.combat={}
    sis.components.health={GetPercent=function()return .9 end}
    wc.ghostlybond={summoned=true,ghost=sis}
    nearby[3]=dog(63)
    nearby[4]=dog(64)
    assert(E.guard_target(wr,29)==d,"four ordinary attackers with sister")
    wc.ghostlybond.summoned=false
    assert(not E.guard_target(wr,29.1),"sister disappeared")
    wc.ghostlybond.summoned=true
    nearby[5]=dog(65)
    assert(not E.guard_target(wr,30),"outnumbered")
    nearby[5]=nil
    nearby[3].prefab="firehound"
    assert(not E.guard_target(wr,31),"mixed wave")
    assert(not E.guard_target(wr,31.1),"mixed wave cached result")
    nearby={d}
    G.TheWorld.state.isnight=true
    assert(not E.guard_target(wr,32),"no light")
    nearby[2]=pit
    assert(E.guard_target(wr,33)==d,"attack at fire")
    d.Transform={GetWorldPosition=function()return 6,0,0 end}
    local stopped=false
    local stop=E.stop
    E.stop=function() stopped=true end
    assert(E.guard_target(wr,34)==d)
    local n=#pushed
    E.guard_fight(wr,d,34)
    assert(stopped and #pushed==n,"do not chase away from light")
    E.stop=stop
    d.components.combat.target=nil
    assert(not E.guard_target(wr,35),"do not pursue")
    d.components.combat.target=w
    G.TheWorld.state.isnight=false
    nearby={d}
    -- The companion has its own lease. No player control or copied host orders.
    local peer=item("wickerbottom",78)
    peer.Transform=w.Transform
    peer.GetDistanceSqToInst=w.GetDistanceSqToInst
    peer.components={combat=wc.combat,inventory=inv,health=wc.health,hunger=wc.hunger}
    peer._jev_companion_owner="local"
    peer._jev_companion_slot={id="buddy2"}
    w.userid="local"
    local other={player=w,buddy=peer,portal_auto=true}
    d.components.combat.target=peer
    assert(E.guard_target(other,36)==d,"armored buddy defends")
    inv.head=nil
    assert(not E.guard_target(other,37),"unarmored buddy")
    inv.head=hat
    other.lease_expired=true
    assert(not E.guard_target(other,38),"expired lease")
    other.lease_expired=false
    peer._jev_companion_owner="different"
    assert(not E.guard_target(other,39),"other owner")
    peer._jev_companion_owner="local"
    nearby[2]=dog(81)
    nearby[2].components.combat.target=peer
    assert(E.guard_target(other,40)==d,"buddy with Wendy and Abigail")
    wc.ghostlybond.summoned=false
    assert(not E.guard_target(other,41),"no solo pack for buddy")
    nearby={d}
    d.components.combat.target=w
    inv.head=nil
    wc.ghostlybond=nil
end
inv.items={regular}
wr.host_return=false
assert(not E.guard_target(wr,26),"manual host")
print("solo spear defense checks passed")
do
    local nut=item("acorn",182)
    nut.components.cookable={product="acorn_cooked"}
    inv.items={nut}
    G.FOODTYPE={SEEDS="SEEDS"}
    local job={op="eat",args={prefab="acorn",total_count=1,task_key="nut",roast_nearby=true}}
    c.eater.caneat={"MEAT"}
    c.eater.preferseating={"MEAT"}
    assert(not A.start(a,job,r),"incompatible diet")
    c.eater.caneat={{types={"SEEDS","MEAT"}}}
    c.eater.preferseating={"SEEDS"}
    c.hunger.current=3
    nearby={}
    a._jev_cooking_fire=nil
    local started,err=A.start(a,job,r)
    assert(not started and err=="need_lit_fire","never eat raw acorn")
    nearby={pit}
    pit.components.fueled.IsEmpty=no
    assert(A.start(a,job,r))
    local cook=pushed[#pushed]
    assert(cook.action=="COOK" and cook.validfn())
    cook:finish()
    nut.prefab="acorn_cooked"
    nut.components.edible={}
    A.progress(a,job,r)
    A.progress(a,job,r)
    local bite=pushed[#pushed]
    assert(bite.action=="EAT" and bite.validfn())
    c.hunger.current=12
    bite:finish()
    assert(A.progress(a,job,r)=="completed" and job.receipt.count==1)
end
do
    a.prefab="wickerbottom"
    c.health.currenthealth=110
    c.sanity={current=90}
    c.hunger.current=80
    a.sg=nil
    inv.hands=nil
    for cap,gain in pairs({blue_cap=10,green_cap=15}) do
        local shroom=item(cap,131)
        shroom.components.perishable={IsFresh=yes}
        shroom.components.edible={}
        inv.items={shroom}
        local job={op="eat",args={prefab=cap,total_count=1,task_key=cap,roast_nearby=true}}
        nearby={}
        a._jev_cooking_fire=nil
        assert(not A.start(a,job,r),"do not eat raw")
        nearby={pit}
        pit.components.fueled.IsEmpty=no
        assert(A.start(a,job,r))
        local cook=pushed[#pushed]
        assert(cook.action=="COOK" and cook.validfn())
        cook:finish()
        shroom.prefab=cap.."_cooked"
        A.progress(a,job,r)
        A.progress(a,job,r)
        local bite=pushed[#pushed]
        assert(bite.action=="EAT" and bite.validfn())
        c.sanity.current=c.sanity.current+gain
        bite:finish()
        assert(A.progress(a,job,r)=="completed" and job.receipt.count==1 and c.hunger.current==80)
    end
end

do
    local cap=item("blue_cap",139)
    c.eater.hungerabsorption,c.eater.healthabsorption,c.eater.sanityabsorption=1,1,1
    c.eater.DoFoodEffects=yes
    cap.components.perishable={IsFresh=yes,IsStale=no}
    cap.components.edible={healthvalue=20,sanityvalue=-15,GetHunger=function() return 12.5 end,
        GetSanity=function() return -15 end,GetHealth=function() return 20 end}
    inv.items={cap}
    c.hunger.current,c.sanity.current=0,90
    local function raw(n)
        return {op="eat",args={prefab=cap.prefab,total_count=n,task_key="blue-rescue"}}
    end
    for _,color in ipairs({"red_cap","green_cap"}) do
        cap.prefab=color
        assert(#A.foods(a)==0 and not A.start(a,raw(1),r))
    end
    cap.prefab="blue_cap"
    assert(not A.start(a,raw(2),r))
    c.hunger.current=40
    assert(#A.foods(a)==0 and not A.start(a,raw(1),r))
    c.hunger.current=0
    c.eater.CanEat=no
    assert(#A.foods(a)==0)
    c.eater.CanEat=yes
    local meal=raw(1)
    assert(A.foods(a)[1].sanity_delta==-15 and A.start(a,meal,r))
    local bite=pushed[#pushed]
    assert(bite.action=="EAT" and bite.validfn())
    cap.components.perishable.IsFresh=no
    assert(not bite.validfn() and #A.foods(a)==0)
    cap.components.perishable.IsFresh=yes
    c.sanity.current=15
    assert(not bite.validfn())
    c.sanity.current=90
    assert(bite.validfn())
    c.hunger.current=12.5
    bite:finish()
    assert(A.progress(a,meal,r)=="completed" and meal.receipt.count==1)
end
