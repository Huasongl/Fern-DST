local function yes() return true end
local function no() return false end
local function full() return 1 end
local function gate(g,x)
    return {GUID=g, prefab="wormhole", IsValid=yes, HasTag=no, x=x, components={teleporter={IsActive=yes}}}
end
local p,d=gate(1,0),gate(2,200)
p.components.teleporter.targetTeleporter=d
d.components.teleporter.targetTeleporter=p
local G={TheWorld={state={isday=true}},Ents={p,d},ACTIONS={JUMPIN="jumpin"}}
local E={dead=no,distance=function(a,b) return math.abs(a.x-b.x) end,position=function(a) return a.x,0 end}
local act
G.BufferedAction=function() return {
    AddSuccessAction=function(self,f) self.success=f end, AddFailAction=function(self,f) self.fail=f end} end
local a={x=2,_jev_companion_owner="owner",_jev_companion_slot={},sg={HasStateTag=no},
    components={locomotor={PushAction=function(_,action) act=action end},health={GetPercent=full},
        hunger={GetPercent=full},sanity={current=140,max=200}}}
local api=require("jev_companion_wormhole").new(G,E)
local q={args={target_guid=1}}
local scan={pois={{guid=p.GUID,prefab=p.prefab},{guid=d.GUID,prefab=d.prefab}}}
assert(api.start(a,q,0) and act.validfn())
act.success()
assert(not api.progress(a,q,1))
api.enrich(scan)
assert(not scan.pois[1].exit and not scan.pois[2].exit)
a.x=201
assert(api.progress(a,q,3)=="completed")
api.enrich(scan)
assert(scan.pois[1].exit.x==200 and scan.pois[2].exit.x==0)
q={args={target_guid=2}}
assert(not api.start(a,q,5))
a.components.sanity.current=100
assert(not api.start(a,q,70))
a.components.sanity.current=150
assert(api.start(a,q,71))
assert(api.progress(a,q,82)=="failed" and not act.validfn())
