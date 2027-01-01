package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local Start=require("jev_buddy_start")
local function yes() return true end
local function no() return false end
local opening=Start.default_goal("survive")
assert(opening:find("探图") and opening:find("装备") and opening:find("共用营地"))
assert(Start.default_goal("unknown")==opening)
assert(Start.default_goal("winter")~=opening and Start.default_goal("explore")~=opening)
for _,name in ipairs({"小克","肥鱼","温蒂","薇克巴顿","阿吉","小妮"}) do
    assert(not opening:find(name))
end
local function check_start(preset,prebound,wrong)
    local f=Start.new{team=preset,mode="auto",goal="survive"}
    local c={control={revision=0},deleting={},children={},summon_queue={},roster={}}
    function c:fetch_roster(cb) cb(true) end
    local count=0
    local managed=preset=="host_duo"
    local function bind(first)
        local id=first and "buddy1" or "buddy2"
        local name=first and "肥鱼" or "小克"
        local guid=first and 1 or 2
        c.roster[#c.roster+1]={id=id,name=name,bound=true,guid=guid}
        c.children[id]={team_name=name,token="ok",control={revision=0},requests={},ready=yes,
            snapshot={buddy_id=id,buddy_name=name,buddy={guid=guid,prefab=first and "wendy" or "wilson"},
            host_manager=managed and first,owner={guid=managed and not wrong and 1 or 3}}}
    end
    if prebound then bind(true);bind(false) end
    function c:summon(name,host)
        count=count+1
        assert(count<=2 and name==(count==1 and "肥鱼 wendy" or "小克 wilson"))
        assert(host==(count==1 and managed))
        bind(count==1)
        return true
    end
    function c:set_autonomy(active,goal)
        assert(active and not self.started and #self.roster==2 and goal=="survive")
        self.started=true
    end
    for i=1,7 do f:tick(c,i,true,error,function() assert(wrong) end) end
    assert(f.done and (not not c.started)==not wrong)
    assert(count==(prebound and 0 or (wrong and 1 or 2)))
end
check_start("host_duo",false,false)
check_start("host_duo",true,false)
check_start("host_duo",false,true)
check_start("duo",false,false)

local opts={}
local env=setmetatable({}, {__index=_G})
local chunk=assert(loadfile("Fern-DST/mods/team_capabilities/modinfo.lua"))
setfenv(chunk,env);chunk()
for _,entry in ipairs(env.configuration_options) do opts[entry.name]=entry.default end
assert(opts.buddy_team=="host_wicker_squad" and opts.buddy_start=="auto")
local choices={}
for _,entry in ipairs(env.configuration_options) do
    if entry.name=="buddy_team" then
        for _,v in ipairs(entry.options) do choices[v.data]=true end
    end
end
assert(not choices.host_squad and not choices.host_wendy_squad)
for _,name in ipairs({"host_wendy","host_duo","host_duo_wicker","host_wicker_trio","duo","squad","feiyu",opts.buddy_team}) do
    assert(choices[name],name)
end
local function check_roster(preset,size,owner)
    local team=Start.new{team=preset,mode=opts.buddy_start,goal="survive",host_prefab=owner==2 and "wickerbottom" or "wendy"}
    local c={control={revision=0},deleting={},children={},summon_queue={},roster={}}
    function c:fetch_roster(cb) cb(true) end
    local names={"肥鱼","小克","阿吉","小妮"}
    local prefabs={"wendy",(preset=="host_wicker_squad" or preset=="host_wicker_trio" or preset=="host_duo_wicker") and "wickerbottom" or "wilson","winona","wathgrithr"}
    function c:summon(name,managed,preset_id)
        local n=#self.roster+1
        local i=(preset=="host_wicker_trio" and n==3) and 4 or n
        assert(n<=size and managed==(i==owner) and name==names[i].." "..prefabs[i])
        local id="buddy"..i
        assert(preset_id==id)
        self.roster[n]={id=id,name=names[i],bound=true,guid=i}
        self.children[id]={team_name=names[i],token="ok",control={revision=0},requests={},ready=yes,
            snapshot={buddy_id=id,buddy_name=names[i],buddy={guid=i,prefab=prefabs[i]},
                host_manager=managed,owner={guid=owner}}}
        return true
    end
    function c:set_autonomy(on,goal) assert(on and not self.started and #self.roster==size);self.started=true end
    for i=1,9 do team:tick(c,i,true,error,error) end
    assert(team.done and c.started)
end
check_roster(opts.buddy_team,4,2)
check_roster("host_wicker_trio",3,2)
check_roster("host_duo",2,1)
check_roster("host_duo_wicker",2,1)
check_roster("host_duo_wicker",2,2)
check_roster("host_wendy",1,1)
check_roster("squad",4,5)
-- Exercise the real client allocator. The third member needs buddy4 even
-- when the lower, unused Winona slot is free.
do
    local Client=require("jev_companion_client")
    local function new_team(roster)
        local c=Client.new_team{nonce="trio", now=function() return 0 end,
            notice=function(text) assert(text:find("占用")) end, send=function() end}
        c.roster=roster
        function c:fetch_roster(cb) cb(true) end
        return c
    end
    local roster={{id="buddy1",name="肥鱼"},{id="buddy2",name="小克"}}
    local trio=new_team(roster)
    assert(trio:summon("小妮 wathgrithr",false,"buddy4"))
    assert(trio.children.buddy4 and not trio.children.buddy3)
    local manual=new_team(roster)
    assert(manual:summon("阿吉 winona",false))
    assert(manual.children.buddy3 and not manual.children.buddy4)
    local occupied=new_team({{id="buddy4",name="其他伙伴"}})
    occupied:summon("小妮 wathgrithr",false,"buddy4")
    assert(not next(occupied.children) and not occupied.summon_pending)
    assert(not occupied:summon("小妮 wathgrithr",false,"self"))
end
local warned=false
local bad={TheNet={GetIsHosting=yes,IsDedicated=no},ThePlayer={prefab="wilson"}}
assert(not Start.host(bad,function(k) return opts[k] end,function() warned=true end))
assert(warned)
local function trio_options(k)
    if k=="buddy_team" then return "host_wicker_trio" end
    return opts[k]
end
assert(not Start.host(bad,trio_options,function(msg) assert(msg:find("薇克巴顿")) end))
for _,old in ipairs({"host_wendy_squad","host_squad"}) do
    local msg
    assert(not Start.host(bad,function(k) if k=="buddy_team" then return old end return opts[k] end,
        function(s) msg=s end))
    assert(msg and msg:find("重新选择"))
end
local owner={prefab="wickerbottom",userid="host"}
local hostenv={ThePlayer=owner,TheNet={GetIsHosting=yes,IsDedicated=no},TheWorld={},pcall=function() return true,string.rep("a",64) end}
assert(Start.host(hostenv,trio_options,error))
local W=require("jev_companion_world")
local manager=W.new(hostenv,nil,nil,nil,nil,{host_wicker=true})
assert(manager.is_host_manager(owner))
local dual=W.new(hostenv,nil,nil,nil,nil,{duo_wicker=true,host_wendy=true})
assert(dual.is_host_manager(owner) and not dual.wicker_squad)
assert(not dual.is_host_manager({userid="guest",prefab="wickerbottom"}))
assert(Start.host(hostenv,function(k) if k=="buddy_team" then return "host_duo_wicker" end return opts[k] end,error))
assert(not manager.is_host_manager({userid="guest",prefab="wickerbottom"}))
assert(not W.new(hostenv,nil,nil,nil,nil,{host_manager=true}).is_host_manager(owner))
local tick=assert(Start.host(hostenv,function(k) return opts[k] end,error))
local prediction=true
owner.components={locomotor={}}
function owner:EnableMovementPrediction(on) prediction=on end
local child={control={enabled=true,mode="autonomous"},snapshot={host_manager=true,bound=true,owner={guid=3},buddy={guid=3}}}
local connected={children={buddy2=child},control={revision=1}}
tick(connected,1,true)
assert(not prediction)
child.control.enabled=false
tick(connected,2,true)
assert(prediction)
-- Verify the actual client checkpoint and reconnect with the second slot as host.
do
    local now=0
    local t=require("jev_companion_client").new_team{
        now=function() return now end,nonce="world",http_enabled=true,notice=yes,
        http=function(q,cb) cb({sequence=q.sequence,session_id=q.session_id,server_id="same"}) end}
    t.fetch_roster=yes
    for i,prefab in ipairs({"wendy","wickerbottom","winona","wathgrithr"}) do
        local id="buddy"..i
        t.roster[i]={id=id,guid=i,name=id,bound=true}
        local c={token=id,tick=yes,ready=yes,last_snapshot=0,result_order={},control={revision=0},
            snapshot={token=id,bound=true,buddy_id=id,buddy_name=id,owner={guid=2},world={world_id="home"},
                buddy={guid=i,prefab=prefab},host_manager=i==2}}
        function c:interrupt(_,_,_,goal)
            self.control={enabled=goal~=nil,mode=goal and "autonomous" or "stay",goal=goal,revision=self.control.revision+1}
        end
        t.children[id]=c
    end
    t:set_autonomy(true,"farm")
    t:tick(false)
    assert(t.last_auto and t.last_auto.owner==2)
    now=6
    t:tick(false)
    assert(t.control.enabled and not t.reconnect and t.children.buddy2.control.revision==3)
    t.children.buddy2.snapshot.buddy.prefab="wendy"
    now=7
    t:tick(false)
    assert(not t.last_auto)
end
do
    local portal={IsValid=yes,HasTag=function(_,tag) return tag~="haunted" end,IsInLimbo=no,components={hauntable={}}}
    local haunted=false
    hostenv.TheSim={FindEntities=function() return {portal} end}
    hostenv.ACTIONS={HAUNT="haunt"}
    hostenv.BufferedAction=function(a,p,action) assert(a==owner and p==portal);return action end
    owner.HasTag=yes
    owner.Transform={GetWorldPosition=function() return 0,0,0 end}
    owner.components.locomotor={PushAction=function(_,act) haunted=act=="haunt" end}
    owner._jev_companion_owner=owner.userid
    owner._jev_companion_slot={id="buddy2",host_manager=true}
    manager.distance=function() return 2 end
    assert(manager.return_ghost({buddy=owner,player=owner,is_self=true,host_return=true},1) and haunted)
end
local B=require("jev_layout/buildings")
local S=require("jev_layout/space")
local R=require("jev_layout/planting/rows")
local P=require("jev_layout/planting/plots")
local objs={}
local G={TheWorld={Map={GetTileAtPoint=function() return 0 end}},WORLD_TILES={FARMING_SOIL=55},
         TheSim={FindEntities=function() return objs end}}
local E={position=function(e) return e.x,e.z end,valid_point=yes}
local home={x=0,z=0}
local a={_jev_companion_places={home=home}}
local function add(name,p)
    objs[#objs+1]={x=p.x,z=p.z,HasTag=no,prefab=name,components={pickable={transplanted=true}}}
end
add("multiplayer_portal",{x=0,z=0})
local gate_area=S.read(G,E,home)
for _,kind in ipairs({"science","kitchen","hearth","storage","rest"}) do
    assert(not S.fit(gate_area,-4,-4,kind),kind)
    assert(S.fit(gate_area,-8,-8,kind),kind)
    assert(S.fit(gate_area,-7,0,kind),kind)
end
assert(S.fit(gate_area,-5.5,-5.5,"field")) -- fields keep their existing clearance
local moon_gate={prefab="multiplayer_portal_moonrock",x=10,z=-20,HasTag=no}
local moon_area=S.read(G,E,{x=10,z=-20},{moon_gate})
assert(not S.fit(moon_area,6,-24,"science"))
assert(S.fit(moon_area,2,-28,"science"))
assert(S.fit(moon_area,14,-16,"science"))
assert(S.fit(S.read(G,E,{x=-4,z=-4},{}),-4,-4,"science"))
local gate_backup=E.valid_point
E.valid_point=function(_,x,z) return x<0 and z<0 end
local behind=assert(B.candidates(G,E,a,"researchlab",-4,-4,8)[1])
assert(-(behind.x+behind.z)/math.sqrt(2)>=10 or math.abs(behind.x-behind.z)/math.sqrt(2)>=4.5)
E.valid_point=gate_backup
local function place(name)
    local pt=assert(B.candidates(G,E,a,name,0,0,6)[1],name)
    assert(S.d2(pt.x,pt.z,home)>=25)
    add(name,pt)
    return pt
end
local lab=place("researchlab")
assert(lab.x+lab.z>0,"prefer the visible side of the portal")
a._jev_companion_places.home=lab
local pit=place("firepit")
local pot=place("cookpot")
local chest=place("treasurechest")
for _,pt in ipairs({pit,pot,chest}) do
    assert(pt.x+pt.z>=0 or math.abs(pt.x-pt.z)/math.sqrt(2)>=4.5)
end
assert(S.d2(pot.x,pot.z,chest)>=9)
assert(not B.candidates(G,E,a,"campfire",0,0,6))
-- The future machine must fit even before its recipe has been unlocked.
local area0=S.read(G,E,lab)
local c=assert(area0.center)
assert(not S.fit(area0,c.x,c.z,"storage") and not P.score(area0,c.x,c.z,G.TheWorld.Map))
assert(S.d2(pit.x,pit.z,c)>15*15)
local original=#objs
for _,name in ipairs({"berrybush","grass","sapling"}) do
    local xs,zs={},{}
    for i=1,4 do
        local area=S.read(G,E,lab)
        local p=assert(R.sites(area,"dug_"..name)[1],name)
        assert(p.remaining==5-i)
        assert(S.d2(p.x,p.z,c)<15*15 and S.d2(p.x,p.z,c)>=3.5*3.5)
        xs[p.x]=true;zs[p.z]=true
        add(name,p)
    end
    local nx,nz=0,0
    for _ in pairs(xs) do nx=nx+1 end
    for _ in pairs(zs) do nz=nz+1 end
    assert(nx==2 and nz==2)
end
local woods=assert(R.woodlot(S.read(G,E,lab),lab.x,lab.z,12)[1])
assert(S.d2(woods.x,woods.z,c)>17*17)
for i=#objs,original+1,-1 do objs[i]=nil end
local first=R.sites(S.read(G,E,home),"dug_berrybush")[1]
add("berrybush",first)
local nextsite=R.sites(S.read(G,E,home),"dug_berrybush")[1]
assert(first.x==nextsite.x or first.z==nextsite.z)
assert(S.d2(nextsite.x,nextsite.z,pot)>=16 and S.d2(nextsite.x,nextsite.z,pit)>=42.25)
objs={}
add("multiplayer_portal",{x=0,z=9})
assert(not S.fit(S.read(G,E,home),0,2,"storage"))
add("pond",{x=10,z=3})
local area=S.read(G,E,home)
assert(P.score(area,8,3,G.TheWorld.Map)>P.score(area,-8,3,G.TheWorld.Map))
E.valid_point=function(_,x,z) return x>0 end
assert(B.candidates(G,E,a,"cookpot",0,0,6)[1].x>0)
G.TheWorld.Map.GetTileAtPoint=function() return 55 end
assert(#B.candidates(G,E,a,"cookpot",0,0,6)==0 and #R.sites(area,"dug_grass")==0)
do
    local host={userid="owner",components={inventory={FindItems=function() return {} end}}}
    local env={AllPlayers={host},TheSim={},TheWorld={state={}},ACTIONS={USEITEMON={},STOPUSINGITEM={}}}
    local bell=require("jev_beefalo_bell").new(env,{is_host_manager=function(a) return a==host end})
    assert(bell.scan(host,{}))
    for i=1,4 do
        local npc={_jev_companion_slot={},_jev_companion_owner=host.userid,_jev_companion_created_for=host.userid}
        table.insert(env.AllPlayers,npc)
        assert(bell.scan(host,{}))
        assert(not bell.scan(npc,{}))
        npc._jev_companion_created_for="other"
        assert(not bell.scan(host,{}))
        npc._jev_companion_created_for=host.userid
    end
    table.insert(env.AllPlayers,{userid="another"})
    assert(not bell.scan(host,{}))
    env.AllPlayers={host,{}}
    assert(not bell.scan(host,{}))
end
print("duo and layout checks passed")
