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
print("solo host checks passed")
