package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local World=require("jev_companion_world")
local Server=require("jev_companion_server")
local yes=function() return true end
local no=function() return false end
local count,nextid,last,reply=0,0
local items={
    wendy={"abigail_flower"}, wickerbottom={"papyrus","papyrus"},
    wathgrithr={"spear_wathgrithr","wathgrithrhat","meat","meat","meat","meat"},
    winona={"sewing_tape","sewing_tape","sewing_tape"}, wilson={}
}
local function actor(prefab)
    nextid=nextid+1
    local a={prefab=prefab,GUID=nextid,sg={},bag={},starting_inventory=items[prefab],
        components={locomotor={},health={IsDead=no},inventory={}},IsValid=yes,HasTag=no,
        Transform={GetWorldPosition=function() return 0,0,0 end,SetPosition=yes},
        OnNewSpawn=function() error("must not fire a human join") end}
    function a:Remove() self.removed=true end
    last=a
    return a
end
local native={GivePlayerStartingItems=function(a,list)
    assert(not a.userid and list==a.starting_inventory)
    count=count+1
    for _,id in ipairs(list) do a.bag[id]=(a.bag[id] or 0)+1 end
end}
package.loaded["prefabs/player_common_extensions"]=native
local G={GetTime=function() return 10 end,SpawnPrefab=actor,
    TheWorld={Map={IsPassableAtPoint=yes,IsAboveGroundAtPoint=yes}},
    TheSim={FindEntities=function() return {} end}}
local env=World.new(G)
local owner=actor("wickerbottom")
owner.userid="host"
local function noop() end
local api={now=G.GetTime,spawn_buddy=env.spawn_buddy,dead=env.dead,stop=noop,
    snapshot=function() return {} end,reply=function(_,p) reply=p end,
    is_host_manager=yes,give_flower=function() error("duplicate Wendy grant") end,
    save_buddy=function(a) return {prefab=a.prefab,id=a.GUID,data={bag=a.bag}} end,
    load_buddy=function(record)
        local a=actor(record.prefab)
        a.bag=record.data.bag
        return a
    end}
local team=Server.new_team(api)
local function summon(n,slot,name,character,host)
    team:request(owner,{op="summon",id="test:"..n,seq=n,buddy_id=slot,
        args={name=name,character=character,host_manager=host}})
    assert(reply and reply.status=="completed",reply and reply.reason)
    return team.owners.host.slots[slot].actor
end
assert(summon(1,"buddy2","小克","wickerbottom",true)==owner and count==0)
local w=summon(1,"buddy1","肥鱼","wendy")
assert(w.bag.abigail_flower==1 and count==1)
local a=summon(1,"buddy4","小妮","wathgrithr")
assert(a.bag.spear_wathgrithr==1 and a.bag.wathgrithrhat==1 and a.bag.meat==4)
assert(not a.starting_inventory and count==2)
a.bag.meat=1
assert(summon(2,"buddy4","小妮","wathgrithr")==a and a.bag.meat==1 and count==2)
local saved=team:save()
team=Server.new_team(api)
team:load(saved,{})
assert(summon(3,"buddy4","小妮","wathgrithr").bag.meat==1 and count==2)
assert(summon(3,"buddy1","肥鱼","wendy").bag.abigail_flower==1 and count==2)
assert(env.spawn_buddy(owner,"wickerbottom").bag.papyrus==2)
assert(env.spawn_buddy(owner,"winona").bag.sewing_tape==3)
-- The game mode can replace or empty the character's list.
items.wathgrithr={"twiggy_nut"}
local custom=env.spawn_buddy(owner,"wathgrithr")
assert(custom.bag.twiggy_nut==1 and not custom.bag.meat)
items.wathgrithr={}
assert(not next(env.spawn_buddy(owner,"wathgrithr").bag))
native.GivePlayerStartingItems=function() error("missing native helper") end
local bad,reason=env.spawn_buddy(owner,"wendy")
assert(not bad and reason=="starting_inventory_failed" and last.removed)
