-- Wendy day 8: a validated five-nitre drop must reach the native primitive.
package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local sent={}
local client=require("jev_companion_client").new{
    now=function() return 1 end, nonce="lab", send=function(q) sent[#sent+1]=q end,
}
client.token="test"
client.snapshot={revision=0,token="test",bound=true}
client.last_snapshot=1
local cmd={id="drop",token="test",revision=0,op="drop_item_stack",args={prefab="nitre",count=5}}
client:apply_command(cmd)
client:apply_command(cmd)
assert(#sent==1 and sent[1].op==cmd.op,"drop must be forwarded exactly once")
local q=sent[1]
local function yes() return true end
local inv={itemslots={{prefab="nitre",IsValid=yes,HasTag=function() return false end,
    components={inventoryitem={},stackable={StackSize=function() return 5 end}}}}}
function inv:DropItem(item,whole)
    assert(whole and self.itemslots[1]==item)
    self.itemslots[1]=nil
    return item
end
local dropped_item=inv.itemslots[1]
dropped_item.GUID=1234
local a={GUID=1,components={inventory=inv}}
local E={now=function() return 10 end, valid_point=yes,position=function() return 0,0 end}
local P=require("jev_nextgen_primitives").new({Vector3=function() return {} end},E,{})
assert(P.can_handle(q.op) and P.start(a,q,{}))
local status,reason,data=P.step(a,q,{})
assert(status=="completed" and reason=="stack_dropped" and data.dropped==5)
client:receive({id=q.id,seq=q.seq,op=q.op,status=status,reason=reason,data=data})
assert(client.results.drop.data.dropped==5)
local memory=require("jev_camp_memory")
assert(memory.resting(a,dropped_item,11))
assert(not memory.resting({GUID=2},dropped_item,11))
assert(not memory.resting(a,dropped_item,56))
local ok,why=P.start(a,{op=q.op,args={prefab="abigail_flower",whole_stack=true}},{})
assert(not ok and why=="protected_item")
ok,why=P.start(a,{op=q.op,args={prefab="nitre",count=41}},{})
assert(not ok and why=="invalid_drop_count")
