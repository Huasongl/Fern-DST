-- A hungry player eats the first carrot during the second handoff animation.
local function carrot()
    return {prefab="carrot",components={inventoryitem={}},
        IsValid=function() return true end,HasTag=function() return false end}
end
local function inventory()
    return {maxslots=2,itemslots={},CanAcceptCount=function() return 1 end}
end
local from,to=inventory(),inventory()
local function alive() return true end
local target={IsValid=alive,components={inventory=to,trader={}}}
local actor={IsValid=alive,components={inventory=from,locomotor={PushAction=function() end}}}
local G={ACTIONS={GIVETOPLAYER=1},BufferedAction=function()
    return {AddFailAction=function(self,f) self.fail=f end,AddSuccessAction=function(self,f) self.success=f end}
end}
local E={dead=function() return false end,distance=function() return 1 end,stop=function() end}
local storage=require("jev_companion_storage").new(G,E)
local r={resolve_buddy=function() return target end}
local function transfer(key)
    local q={op="give_buddy",args={task_key=key,target_buddy_id="buddy2",prefab="carrot",total_count=2}}
    r.active=q
    assert(storage.start(actor,q,r))
    local status=storage.progress(actor,q,r)
    if status then return status end
    assert(q.giving.validfn())
    return q
end
from.itemslots={carrot(),carrot()}
local first=transfer("lunch")
to.itemslots[1],from.itemslots[1]=from.itemslots[1],nil
first.giving.success()
assert(storage.progress(actor,first,r)=="completed" and first.receipt.count==1)
local second=transfer("lunch")
to.itemslots[1]=nil
assert(second.giving.validfn())
to.itemslots[1],from.itemslots[2]=from.itemslots[2],nil
second.giving.success()
assert(storage.progress(actor,second,r)=="completed" and second.receipt.count==2)
assert(transfer("lunch")=="completed")
-- Native success without a corresponding receipt must still fail.
from.itemslots[1]=carrot()
local lost=transfer("missing")
from.itemslots[1]=nil
lost.giving.success()
assert(storage.progress(actor,lost,r)=="failed" and lost.receipt.count==0)
