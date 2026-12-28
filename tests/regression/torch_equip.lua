-- A delayed request can reach the server after the survival reflex has already
-- put this same torch in hand. Re-equipping it must never remove it again.
package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local G={TheWorld={state={isnight=true}},EQUIPSLOTS={HANDS="hands"},ACTIONS={EQUIP={}}}
local A=require("jev_companion_actions").new(G,{})
local fuel,restricted,changes,busy=0.73,false,0,false
local torch={prefab="torch",GUID=17,IsValid=function() return true end,components={
    fueled={GetPercent=function() return fuel end},
    equippable={equipslot="hands",IsRestricted=function() return restricted end}}}
local hand=torch
local inv={
    FindItems=function(_,test) return test(torch) and {torch} or {} end,
    IsItemEquipped=function(_,item) return hand==item end,
    Equip=function(_,item) assert(hand~=item);hand=item;changes=changes+1;return true end,
}
local actor={components={inventory=inv},sg={HasStateTag=function() return busy end}}
function G.BufferedAction() error("night torch must not queue another inventory change") end
local function request()
    return {op="equip",args={item_guid=17}}
end
local q=request()
assert(A.start(actor,q,{}))
assert(A.progress(actor,q,{})=="completed" and changes==0)
hand=nil
q=request()
assert(A.start(actor,q,{}))
assert(A.progress(actor,q,{})=="completed" and changes==1 and hand==torch)
busy=true
hand=nil
q=request()
assert(A.start(actor,q,{}) and q.deferred)
hand=torch
busy=false
A.progress(actor,q,{})
assert(A.progress(actor,q,{})=="completed" and changes==1)
restricted=true
assert(not A.start(actor,request(),{}))
restricted=false
fuel=0
assert(not A.start(actor,request(),{}))
fuel=1
hand=nil
inv.Equip=function() return false end
assert(not A.start(actor,request(),{}))
