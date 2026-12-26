package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local M=require("jev_continuous")
local function yes() return true end
local function no() return false end
local function action()
    return {options={},IsValid=yes,AddSuccessAction=function(self,fn) self.hit=fn end,
            AddFailAction=function(self,fn) self.fail=fn end}
end
local G={FRAMES=1/30,EQUIPSLOTS={HANDS="hands"},ACTIONS={CHOP="chop",MINE="mine"},
         BufferedAction=action,CanEntitySeeTarget=yes}
local tool={IsValid=yes,components={tool={CanDoAction=yes}}}
local E={dead=no,now=function() return 1 end,distance=function() return 1 end}
local actor={IsValid=yes,HasTag=no,GetBufferedAction=no,components={inventory={
    GetEquippedItem=function() return tool end,IsFull=no}},sg={}}
local w={CanBeWorked=yes,GetWorkLeft=function(self) return self.left end}
local node={IsValid=yes,HasTag=no,IsActionValid=yes,components={workable=w}}
local r={is_self=true,host_return=true,buddy=actor}
function actor:DoTaskInTime(delay,fn) self.delay=delay;self.next=fn end
function actor:PushBufferedAction(act) self.pushed=act end
function actor.sg:HasStateTag(tag) return tag=="chopping" or tag=="mining" end
for _,kind in ipairs({"MINE","CHOP"}) do
    local n=kind=="CHOP" and 15 or 6
    local frame=kind=="CHOP" and 2 or 7
    actor.sg.GetTimeInState=function() return frame/30 end
    for _,stop in ipairs({"none","danger","cancel","broken","no_light"}) do
        local q={started=0,args={work=kind},work_before=n,work_component=w,work_target=node}
        r.active=q
        local act=action()
        M.work(G,E,actor,q,r,tool,act)
        for i=1,n do
            w.left=n-i
            actor.next=nil;actor.pushed=nil
            act.hit()
            if i==n then assert(not actor.next and q.swings==n);break end
            assert(q.repeat_pending and math.abs(actor.delay-(14-frame)/30)<.0001)
            if stop=="danger" then E.threats=function() return {1} end end
            if stop=="cancel" then r.active=nil end
            if stop=="broken" then tool.IsValid=no end
            if stop=="no_light" then actor.LightWatcher={IsInLight=no} end
            actor.next()
            E.threats=nil;tool.IsValid=yes;actor.LightWatcher=nil
            assert(not q.repeat_pending)
            if stop~="none" then assert(not actor.pushed);break end
            act=actor.pushed
            assert(act and act.options.no_predict_fastforward and q.work_before==w.left)
        end
    end
end
local q={started=0,args={target_guid=1,follow_guids={2,3,4},goal_count=1,main_product="cutgrass"},
         origin_x=0,origin_z=0}
r.active=q
E.collect_target=function(a,id) return {guid=id,product=id==2 and "cutgrass" or "silk",
    distance=1,x=1,z=0,can_take=true} end
E.count=function(a,p) return p=="cutgrass" and 1 or 0 end
E.valid_point=yes
E.clear_collect_path=function(a,t) return t.guid~=3 end
E.collect=function(a,t) assert(t.guid==4);return true end
assert(M.collect(E,actor,r,q,1) and q.product=="silk" and q.before==0)
assert(not M.collect(E,actor,r,q,2) and #q.picked==2 and q.picked[2]==4)
-- Juicy berries need a second vanilla action. A bush hit alone is never loot.
local bush={guid=200,prefab="berrybush_juicy",product="berries_juicy",kind="pick",x=3,z=1}
local fruit=function(id)
    return {guid=id,prefab="berries_juicy",product="berries_juicy",kind="pickup",x=3,z=1,can_take=true,distance=2}
end
local count,drops,issued,clock
local function fresh()
    count,drops,issued,clock=0,{}, {},0
    E.now=function() return clock end
    E.count=function() return count end
    E.juicy_drops=function() return drops end
    E.clear_collect_path=function(a,t) return t.guid~=301 end
    E.collect=function(a,t,success,failure)
        issued[#issued+1]={guid=t.guid,ok=success,fail=failure}
        return true
    end
    q={started=0,product=bush.product,before=0,args={target_guid=bush.guid}}
    r.active=q
    assert(M.start_collect(E,actor,q,bush))
end
local function tick(time)
    clock=time
    return M.progress_collect(E,actor,r,q,time)
end
fresh()
assert(not tick(3))
issued[1].ok()
drops={fruit(301),fruit(302),fruit(303)}
assert(not tick(3.1) and #issued==1)
assert(not tick(3.5) and issued[2].guid==302)
assert(not tick(3.7) and #issued==2)
issued[2].fail()
assert(not tick(3.9) and issued[3].guid==303)
count=3
assert(tick(4.2)=="completed")
fresh()
issued[1].ok()
drops={fruit(311),fruit(312),fruit(313)}
for j=1,3 do
    assert(not tick(.5*j) and issued[j+1].guid==310+j)
    count=count+1
end
assert(tick(2)=="completed")
fresh()
issued[1].ok()
drops={fruit(301)}
assert(select(2,tick(1.6))=="berry_path_blocked" and #issued==1)
fresh()
issued[1].ok()
assert(select(2,tick(1.6))=="berry_drop_missing")
fresh()
issued[1].fail()
assert(select(2,tick(1))=="berry_pick_failed")
fresh()
assert(select(2,tick(8.1))=="berry_pick_timeout")
fresh()
issued[1].ok()
drops={fruit(302)}
drops[1].can_take=false
assert(select(2,tick(1.6))=="berry_inventory_full")
fresh()
issued[1].ok()
drops={fruit(302)}
r.escape=true
assert(select(2,tick(1))=="berry_pickup_unsafe" and #issued==1)
r.escape=nil
fresh()
issued[1].ok()
drops={fruit(302)}
assert(not tick(.6))
assert(select(2,tick(3.2))=="berry_pickup_timeout")
fresh()
issued[1].ok()
drops={fruit(302)}
assert(not tick(.6))
count=1
drops={}
assert(tick(1.7)=="completed")
fresh()
q.berry=nil
assert(M.start_collect(E,actor,q,fruit(400)) and not q.berry)
assert(select(2,tick(8.1))=="action_timeout")
count=1
assert(tick(8.2)=="completed")
-- A bush can also be the second target in an ordinary pickup chain.
fresh()
q.berry=nil
q.args={target_guid=5,follow_guids={200},main_product="twigs",goal_count=3}
q.product="twigs";q.origin_x=2;q.origin_z=2
E.collect_target=function() return bush end
bush.can_take=true;bush.distance=2
E.count=function(a,p) return p=="twigs" and 1 or count end
assert(not tick(.5) and q.berry and q.product=="berries_juicy")
issued[2].ok()
drops={fruit(305)}
assert(not tick(1) and issued[3].guid==305)
count=3
local outcome,why,data=tick(1.5)
assert(outcome=="completed" and #data.picked==2 and data.picked[2]==200)
-- Run the actual work dispatcher and poller with a simulated managed host.
G.Ents={[21]=node}
node.GUID=21;node.prefab="evergreen"
E.position=function() return 0,0 end
E.is_host_manager=yes
w.GetWorkAction=function() return G.ACTIONS.CHOP end
actor.components.locomotor={PushAction=function(_,act) actor.pushed=act end}
actor._jev_companion_slot={host_manager=true}
r.player=actor
local A=require("jev_companion_actions").new(G,E)
local function job(continuous)
    w.left=3
    actor.pushed=nil
    local cmd={op="work",args={target_guid=21,work="CHOP",continuous=continuous},started=0}
    r.active=cmd
    assert(A.start(actor,cmd,r) and actor.pushed)
    return cmd
end
local cmd=job(true)
for n=2,0,-1 do
    w.left=n
    actor.pushed.hit()
    if n>0 then
        assert(A.progress(actor,cmd,r)==nil)
        actor.next()
    end
end
local status,reason=A.progress(actor,cmd,r)
assert(status=="completed" and reason=="work_finished")
cmd=job(false)
w.left=2;actor.pushed.hit()
assert(select(2,A.progress(actor,cmd,r))=="work_progressed")
print("Native work and nearby collection checks passed")
