-- Lua 5.1, from repo root. Simulate engine entities, run native storage code.
package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local Farm=require("jev_home_farm")
local function yes() return true end
local function no() return false end
local G={Ents={}}
local E={position=function(e) return e.x,0 end, distance=function(a,b) return math.abs(a.x-b.x) end,
    is_host_manager=yes,dead=no,stop=yes,now=function() return 1 end,
    follow=function(a,e) a.walk=e end}
local function actor(owner)
    return {userid=owner,prefab="wendy",x=0,_jev_companion_owner=owner,
        _jev_companion_slot={id="buddy1",host_manager=true},
        _jev_companion_places={home={x=0,z=0}},components={}}
end
local function chest(id,x)
    local c={slots={},numslots=9,CanTakeItemInSlot=yes,IsOpenedByOthers=no}
    function c:Open(a) self.viewer=a end
    function c:Close() self.viewer=nil end
    function c:IsOpenedBy(a) return self.viewer==a end
    function c:GiveItem(item,slot) self.slots[slot]=item;item.components.inventoryitem.owner=self end
    local e={GUID=id,x=x,prefab="treasurechest",IsValid=yes,HasTag=no,components={container=c}}
    function e:OnSave(data) data.original=true;return {111} end
    function e:OnLoad(data) self.loaded=data.original end
    G.Ents[id]=e
    Farm.attach_storage(e)
    return e
end
local f=Farm.new(G,E)
local a,other=actor("host"),actor("other")
local bin,foreign=chest(1,5),chest(2,1)
assert(not f.scan(a,{}))
assert(not f.shared_storage(a,{foreign}).has_supplies_bin)
a._jev_companion_slot.host_manager=false
f.mark_bin(a,foreign)
assert(not foreign._jev_solo_owner)
a._jev_companion_slot.host_manager=true
f.mark_bin(a,chest(3,20))
assert(not a._jev_supplies_bin)
f.mark_bin(a,bin)
f.mark_bin(a,foreign)
assert(f.shared_storage(a).supplies_bin==1 and not a._jev_seed_bin)
assert(not f.shared_storage(other,{bin}).supplies_bin)
a.x=50
local away=f.shared_storage(a)
assert(away.has_supplies_bin and not away.near_home and not away.supplies_bin)
local data={}
assert(bin:OnSave(data)[1]==111 and data.original)
local saved=chest(4,5)
saved:OnLoad(data)
assert(saved.loaded)
a=actor("host")
assert(f.shared_storage(a,{foreign,saved}).supplies_bin==4)
local silk={IsValid=yes,HasTag=no,prefab="silk",components={inventoryitem={owner=a}}}
local inv={itemslots={silk},maxslots=15}
function inv:RemoveItem(item) assert(item==silk);self.itemslots[1]=nil;return item end
a.components.inventory=inv
local s=require("jev_companion_storage").new(G,E)
local r,q={}, {op="deposit",args={container_guid=4,task_key="test1",prefab="silk",total_count=1}}
assert(s.start(a,q,r))
assert(not s.progress(a,q,r) and a.walk==saved and inv.itemslots[1]==silk)
a.x=3
assert(s.progress(a,q,r)=="completed" and not inv.itemslots[1] and saved.components.container.slots[1]==silk)
assert(r.transfer_totals.test1.count==1)
-- Same numeric id, different entity.
assert(not f.shared_storage(a,{chest(4,5)}).has_supplies_bin)
local manager=actor("team")
manager.prefab="wilson"
manager._jev_companion_slot={id="buddy2",host_manager=true,camp_manager=yes}
f.mark_bin(manager,foreign)
assert(manager._jev_supplies_bin==foreign and not foreign._jev_solo_owner)
local host=actor("solo")
local first,second=chest(7,3),chest(8,-3)
f.mark_bin(host,first,true)
f.mark_bin(host,second,true)
local info=f.shared_storage(host,{first,second,foreign})
assert(info.solo_bin_count==2 and info.supplies_bins[1]==7 and info.supplies_bins[2]==8)
host.x=50
assert(#f.shared_storage(host,{}).supplies_bins==0)
host.x=0
chest(7,3)
assert(f.shared_storage(host,{}).supplies_bin==8)

local peer=actor("solo")
peer.userid=nil
peer.prefab="wilson"
peer._jev_companion_slot={id="buddy2",camp_manager=function() return host end}
local third=chest(9,4)
f.mark_bin(peer,third,true)
assert(third._jev_solo_owner=="solo" and f.shared_storage(host,{third,second}).solo_bin_count==2)
assert(f.shared_storage(peer,{foreign,third,second}).supplies_bin==8)
peer.prefab="wickerbottom"
local fourth=chest(11,4)
f.mark_bin(peer,fourth,true)
assert(fourth._jev_solo_owner=="solo")
assert(f.shared_storage(peer,{foreign,fourth}).supplies_bin==11)
assert(f.shared_storage(host,{foreign,fourth}).supplies_bins[3]==11)
peer.x=18
assert(not f.shared_storage(peer,{third}))
peer.x=0
peer._jev_companion_owner="other"
assert(not f.shared_storage(peer,{third}))

-- A managed Wickerbottom owns the public bin. Wendy can only see her own team's bin.
local librarian=actor("book")
librarian.prefab="wickerbottom"
librarian._jev_companion_slot={id="buddy2",host_manager=true,camp_manager=function() return librarian end}
local pantry=chest(10,3)
f.mark_bin(librarian,pantry,true)
local cook=actor("book")
cook.userid=nil
cook._jev_companion_slot={id="buddy1",camp_manager=function() return librarian end}
assert(f.shared_storage(cook,{pantry}).supplies_bin==10)
cook._jev_companion_owner="other"
assert(not f.shared_storage(cook,{pantry}))
