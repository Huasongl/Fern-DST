local review=require("jev_daily_review")
local count=0
local net={IsDedicated=function()return false end,GetIsHosting=function()return true end,
   GetIsServerAdmin=function()return true end,IsServerPaused=function()return false end,
   SetServerPaused=function(_,v) assert(v==true);count=count+1 end}
local function fresh()
    local w={meta={session_identifier="local"},state={cycles=1}}
    function w:WatchWorldState(k,fn) assert(k=="isnight");self.watch=fn end
    function w:DoTaskInTime(delay,fn) assert(delay==15);self.fire=fn end
    return w
end
local G={TheWorld=fresh(),TheNet=net,print=function()end}
local settings={session="local"}
assert(not review.install(G,{}))
assert(not review.install(G,{session="another"}))
assert(review.install(G,settings))
assert(not review.install(G,settings))
local function enter(w,day)
    w.fire=nil
    w.state.cycles=day-1
    w.state.isnight=true
    w.watch(w,true)
end
local w=G.TheWorld
enter(w,2)
assert(w.fire and count==0)
w.fire()
enter(w,2)
assert(not w.fire and count==1)
enter(w,3)
w.state.isnight=false
w.fire()
assert(count==1)
enter(w,4)
G.TheWorld=fresh()
w.fire()
assert(count==1)
w=G.TheWorld
assert(review.install(G,settings))
enter(w,2)
w.fire()
assert(count==2)
enter(w,20)
w.fire()
enter(w,21)
assert(not w.fire and count==3)
G.TheWorld=fresh()
w=G.TheWorld
assert(review.install(G,{session="local",days=40}))
for _,day in ipairs({1,20,21,40}) do
    enter(w,day)
    w.fire()
    enter(w,day)
    assert(not w.fire)
end
enter(w,41)
assert(not w.fire and count==7)

local team={children={buddy1={snapshot={buddy={dead=false}}},buddy2={snapshot={buddy={dead=false}}}}}
G.TheWorld=fresh()
w=G.TheWorld
assert(review.install(G,{session="local",days=20,milestones=true}))
for day=1,21 do
    enter(w,day)
    if day==10 or day==20 then assert(w.fire);w.fire() else assert(not w.fire) end
end
assert(count==9)
local function check() review.check_death(G,w,team) end
check()
team.children.buddy2.snapshot.buddy.dead=true
check();check()
assert(count==10)
team.children.buddy2.snapshot.buddy.dead=false
check()
team.children.buddy1.snapshot.buddy.dead=true
check()
assert(count==11)
net.IsServerPaused=function()return true end
team.children.buddy2.snapshot.buddy.dead=true
check()
net.IsServerPaused=function()return false end
check()
assert(count==11)
G.TheWorld=fresh()
team.children.buddy1.snapshot.buddy.dead=false
check()
team.children.buddy1.snapshot.buddy.dead=true
check()
assert(count==11)

G.TheWorld=fresh()
w=G.TheWorld
team.children.buddy1.snapshot.buddy.dead=false
team.children.buddy2.snapshot.buddy.dead=false
assert(review.install(G,{session="local",days=20,death=true}))
enter(w,8)
w.fire()
assert(count==12)
team.children.buddy1.snapshot.buddy.dead=true
check();check()
assert(count==13)

G.TheWorld=fresh()
w=G.TheWorld
assert(review.install(G,{session="local",days=30,death=true}))
for day=1,30 do
    enter(w,day)
    assert(w.fire)
    w.fire()
    enter(w,day)
    assert(not w.fire)
end
enter(w,31)
assert(not w.fire and count==43)
