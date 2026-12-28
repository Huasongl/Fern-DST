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
