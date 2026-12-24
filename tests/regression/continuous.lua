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
