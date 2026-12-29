package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local M=dofile("Fern-DST/mods/team_capabilities/scripts/jev_buddy_start.lua")
local function run(team,host,expect,character)
    local f=M.new{team=team,mode="auto",goal="survive"}
    local c={control={revision=0},deleting={},children={},summon_queue={},roster={}}
    function c:fetch_roster(cb) cb(true) end
    function c:summon(name,managed)
        assert(not self.summoned and name=="肥鱼 wendy" and managed==(team=="host_wendy"))
        self.summoned=true
        self.roster={{id="buddy1",name="肥鱼",bound=true,guid=2}}
        self.children.buddy1={team_name="肥鱼",token="x",control={revision=0},requests={},
            ready=function() return true end,snapshot={buddy_id="buddy1",buddy_name="肥鱼",
            buddy={prefab=character,guid=2},host_manager=host,owner={guid=host and 2 or 1}}}
        return true
    end
    function c:set_autonomy(on,goal) assert(not self.started and on and goal=="survive"); self.started=true end
    for i=1,5 do f:tick(c,i,true,error,function() assert(not expect) end) end
    assert(f.done and c.summoned and (c.started==true)==expect)
end
run("host_wendy",true,true,"wendy")
run("host_wendy",false,false,"wendy")
run("host_wendy",true,false,"wilson")
run("feiyu",false,true,"wendy")
run("feiyu",true,false,"wendy")
do
    local team=require("jev_companion_client").new_team{
        nonce="solo",now=function() return 0 end,notice=error,send=function() end}
    function team:fetch_roster(cb) cb(true) end
    assert(team:summon("小克 wickerbottom",true))
    assert(team.children.buddy2 and not team.children.buddy1)
end
-- A verified solo Wickerbottom host gets the same autumn option as Wendy.
do
    local yes=function()return true end
    local G={GetTime=function()return 0 end,TheWorld={state={season="autumn"}},TheNet={GetIsServerOwner=yes},TheSim={},Ents={}}
    local function entity(id,name,x)
        return {GUID=id,prefab=name,components={},IsValid=yes,HasTag=function()return false end,
            Transform={GetWorldPosition=function()return x,0,0 end}}
    end
    local actor=entity(1,"wickerbottom",0)
    actor.userid="local_host"
    actor._jev_companion_owner=actor.userid
    actor._jev_companion_slot={id="buddy2",host_manager=true}
    function actor:GetDistanceSqToInst(e)return (e.Transform:GetWorldPosition())^2 end
    local tree=entity(2,"evergreen",8)
    local other=entity(3,"evergreen",10)
    function G.TheSim:FindEntities() return {tree,other} end
    local E=require("jev_companion_world").new(G,nil,nil,nil,nil,{solo_wicker=true,scan_radius=20})
    local A=require("jev_companion_actions").new(G,E)
    local function report()return A.camp_work(actor,{tree}).trees[1] end
    assert(report().status=="ignitable")
    G.TheWorld.state.israining=true
    assert(report().status=="unsafe")
    G.TheWorld.state.israining=false
    actor._jev_companion_owner="other"
    assert(report().status=="unsafe")
    actor._jev_companion_owner=actor.userid
    for _,tag in ipairs({"structure","player","fire"})do
        other.HasTag=function(_,k)return tag==k end
        assert(report().unsafe_reason=="near_"..tag)
    end
end
print("solo host checks passed")
