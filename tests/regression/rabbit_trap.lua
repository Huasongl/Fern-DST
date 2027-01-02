package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local function yes() return true end
local function no() return false end
local a={GUID=27,x=0,z=0,components={}}
local hole={prefab="rabbithole", IsValid=yes, HasTag=no, x=8,z=0,GUID=71,iscollapsed={value=no}}
local item={GUID=85,prefab="trap",IsValid=yes,HasTag=no,components={trap={isset=false}}}
local inv={IsFull=no,maxslots=1,itemslots={item}}
a.components.inventory=inv
local G={TheWorld={state={}},TheSim={},Ents={[71]=hole},Vector3=function(x,y,z) return {x=x,z=z} end}
local occupied=false
function G.TheSim:FindEntities(x,y,z,rad)
    if rad<1 then return {hole} end
    return occupied and {hole,item} or {hole}
end
local E={valid_point=yes,clear_collect_path=yes,threats=function() return {} end,
         now=function() return 10 end,stop=no,position=function(e) return e.x,e.z end,
         distance=function(u,v) return math.sqrt((u.x-v.x)^2+(u.z-v.z)^2) end}
local steps=0
E.move=function(u,x,z) steps=steps+1;u.x=x;u.z=z end
local drops=0
function inv:DropItem(it,whole,random,pos)
    assert(E.distance(a,hole)<1.5 and it==item and not random)
    drops=drops+1
    self.itemslots[1]=nil
    it.x,it.z=pos.x,pos.z
    it.components.trap.isset=true
    occupied=true
    return it
end
local p=require("jev_nextgen_primitives").new(G,E,{})
local q={op="deploy_structure_item",args={prefab="trap",x=8,z=0}}
local r={buddy=a}
assert(#p.rabbit_holes(a,{hole})==1)
local other={prefab="rabbithole",IsValid=yes,HasTag=no,x=9,z=0,GUID=72}
hole.components={spawner={IsSpawnPending=yes}}
local open=p.rabbit_holes(a,{hole,other})
assert(#open==1 and open[1].guid==72 and not p.start(a,q,r))
hole.components.spawner.IsSpawnPending=no
assert(p.start(a,q,r))
hole.components.spawner.IsSpawnPending=yes
assert(p.step(a,q,r)=="failed" and drops==0)
hole.components.spawner.child={}
assert(#p.rabbit_holes(a,{hole})==1)
hole.components.spawner={IsSpawnPending=no}
G.TheWorld.state.isspring=true
assert(not p.start(a,q,r))
G.TheWorld.state.isspring=false
hole.iscollapsed.value=yes
assert(not p.start(a,q,r))
hole.iscollapsed.value=no
E.clear_collect_path=no
assert(#p.rabbit_holes(a,{hole})==0)
assert(not p.start(a,q,r))
E.clear_collect_path=yes
assert(p.start(a,q,r))
assert(p.step(a,q,r)==nil and steps==1 and drops==0)
occupied=true
assert(p.step(a,q,r)=="failed" and drops==0)
occupied=false
assert(p.start(a,q,r))
r.escape=true
assert(p.step(a,q,r)=="failed" and drops==0)
r.escape=nil
assert(p.start(a,q,r))
assert(select(2,p.step(a,q,r))=="rabbit_trap_set")
assert(drops==1 and E.distance(item,hole)==0 and #p.rabbit_holes(a,{hole})==0)
G.Ents[item.GUID]=item
local trap=item.components.trap
trap.IsSprung=no
trap.HasLoot=no
local check={op="check_rabbit_trap",args={target_guid=item.GUID}}
assert(not p.rabbit_traps(a,{item})[1].ready)
assert(p.start(a,check,r) and p.step(a,check,r)=="failed")
trap.isset=false
trap.IsSprung=yes
trap.HasLoot=yes
assert(p.rabbit_traps(a,{item})[1].ready)
item._jev_trapper=41
assert(not p.start(a,check,r))
item._jev_trapper=a.GUID
local put_away
item.ListenForEvent=function(_,event,fn) if event=="onputininventory" then put_away=fn end end
item.OnSave=function(_,data) data.original=true;return {47} end
item.OnLoad=function(_,data) assert(data.original) end
require("jev_nextgen_primitives").attach_trap(item)
item._jev_trapper_user="owner"
local saved={}
assert(item:OnSave(saved)[1]==47)
put_away(item)
item:OnLoad(saved)
a.userid="stranger"
assert(#p.rabbit_traps(a,{item})==0)
a.userid="owner"
assert(p.rabbit_traps(a,{item})[1].ready)
put_away(item)
assert(#p.rabbit_traps(a,{item})==0)
item._jev_trapper=a.GUID
inv.IsFull=yes
assert(p.step(a,check,r)=="failed")
inv.IsFull=no
a.x=0
assert(p.start(a,check,r))
assert(p.step(a,check,r)==nil and steps==2)
G.ACTIONS={CHECKTRAP={}}
G.BufferedAction=function(actor,target,action)
    assert(actor==a and target==item and action==G.ACTIONS.CHECKTRAP)
    return {AddSuccessAction=function(self,cb) self.success=cb end,AddFailAction=no}
end
a.components.locomotor={PushAction=function(self,act) act.success() end}
assert(p.step(a,check,r)==nil and check.check_sent)
assert(select(2,p.step(a,check,r))=="rabbit_trap_checked")

-- Real execution needs the exact held rabbit and a confirmed increase of small meat.
local sane,valid,forced=true,true,false
local rabbit={GUID=223,prefab="rabbit",IsValid=function() return valid end,HasTag=no,
    components={health={IsDead=no},inventoryitem={GetGrandOwner=function() return a end},
        lootdropper={},timer={TimerExists=function() return forced end},cookable={
        product=function(_,_,who) return sane and who==a and "cookedsmallmeat" or "cookedmonstermeat" end}}}
inv.itemslots[1]=rabbit
local prep={op="prepare_rabbit",args={target_guid=223}}
assert(p.rabbit_meal(a).ready and p.start(a,prep,r))
assert(not p.start(a,prep,{buddy=a,is_self=true}))
assert(not p.start(a,{op=prep.op,args={target_guid=222}},r))
a.components.follower={GetLeader=function() return {} end}
assert(not p.rabbit_meal(a).ready and not p.start(a,prep,r))
a.components.follower=nil
forced=true
assert(not p.rabbit_meal(a))
forced=false
G.TheWorld.state.isnight=true
assert(not p.start(a,prep,r))
G.TheWorld.state.isnight=false
G.ACTIONS.MURDER={}
local sent
G.BufferedAction=function(actor,target,action,obj)
    assert(actor==a and target==nil and action==G.ACTIONS.MURDER and obj==rabbit)
    return {AddSuccessAction=function(self,cb) self.success=cb end,AddFailAction=no}
end
a.components.locomotor.PushAction=function(_,act) assert(not sent); sent=act end
assert(p.step(a,prep,r)==nil and sent.validfn())
assert(p.step(a,prep,r)==nil)
sane=false
assert(not sent.validfn() and not p.start(a,prep,r))
sane=true
inv.itemslots[1]=nil
assert(not sent.validfn())
inv.itemslots[1]=rabbit
assert(sent.validfn())
valid=false
sent.success()
assert(p.step(a,prep,r)=="failed")
inv.itemslots[1]={prefab="smallmeat",IsValid=yes}
local status,reason,result=p.step(a,prep,r)
assert(status=="completed" and reason=="rabbit_prepared" and result.prefab=="smallmeat" and result.target_guid==223)
