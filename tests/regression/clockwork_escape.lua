-- Use real segment validation, with a clockwork on the route and safe side exits.
local now=0
local function yes() return true end
local G={TheWorld={Pathfinder={IsClear=yes},Map={IsPassableAtPoint=yes,IsAboveGroundAtPoint=yes}}}
local a={components={locomotor={}}}
local E={position=function() return 0,0 end,now=function() return now end}
local P=require("jev_companion_perception").new(G,E)
local enemy={guid=10,prefab="knight",x=5,z=0,radius=8}
local function choose(escape)
    return P.escape_point(a,{enemy},{},escape)
end
local hint={goal={x=16,z=0}}
local direct=choose(nil)
assert(direct.x<0,"without a goal, escape for maximum separation")
local flank=choose(hint)
assert(flank.x==0 and math.abs(flank.z)>=12,"prefer clear flank to backtracking")
assert(choose(hint).id==flank.id,"keep the chosen side")
for _,kind in ipairs({"crawlinghorror","terrorbeak"}) do
    enemy.prefab=kind
    enemy.targeting_buddy=true
    local home={goal={x=40,z=0}}
    local side=choose(home)
    assert(side.x==0 and math.abs(side.z)>=12,"nightmare ahead: flank, never cut through it")
    assert(choose(home).id==side.id,"don't alternate between flanks")
    enemy.x=-5
    assert(choose(home).x>0,"nightmare behind: return toward camp")
    enemy.x=5
    G.TheWorld.Pathfinder.IsClear=function(_,x,y,z,tx,ty,tz) return tx<0 and tz==0 end
    assert(choose(home).x<0,"shadow flank cannot ignore blocked ground")
    G.TheWorld.Pathfinder.IsClear=yes
end
enemy.prefab="knight"
enemy.targeting_buddy=nil
G.TheWorld.Pathfinder.IsClear=function(_,x,y,z,tx,ty,tz) return tx<0 and tz==0 end
assert(choose(hint).x<0,"retreat when both sides are blocked")
G.TheWorld.Pathfinder.IsClear=yes
enemy.prefab="hound"
assert(choose(hint).id==direct.id,"keep other escape tactics")
enemy.prefab="bishop"
enemy.radius=P.bishop_radius(enemy.prefab)
assert(enemy.radius==18 and not P.bishop_radius("knight"))
assert(choose(hint).id==direct.id,"do not flank across a bishop's firing line")
enemy.prefab="bishop_nightmare"
assert(P.bishop_radius(enemy.prefab)==18 and choose(hint).id==direct.id)
enemy.prefab="bishop"
enemy.x=19
enemy.targeting_buddy=true
local wide_hint={goal={x=40,z=0}}
assert(choose(wide_hint).x<0,"retreat while the bishop is still pursuing")
enemy.targeting_buddy=false
local wide=choose(wide_hint)
assert(wide.x==0 and math.abs(wide.z)>=12 and (wide.x-enemy.x)^2+wide.z^2>=22^2,
       "take the wide flank only once clear of the inner zone")
assert(choose(wide_hint).id==wide.id,"keep the same wide flank")
G.TheWorld.Pathfinder.IsClear=function(_,x,y,z,tx,ty,tz) return tx<0 and tz==0 end
assert(choose(wide_hint).x<0,"no safe flank available")

-- Opposite stationary threats have overlapping outer buffers. Force a narrow
-- route with a slight x component, where the normal outward-only test fails.
local function marsh(g,x)
    return {guid=g,prefab="tentacle",x=x,z=0,radius=8,kind="hostile"}
end
local pair={marsh(21,-5.75),marsh(22,5.75)}
G.TheWorld.Pathfinder.IsClear=function(_,x,y,z,tx,ty,tz) return tz>3 and tx>0 and tx<tz*.25 end
local exit=P.escape_point(a,pair,{}, {})
assert(exit and exit.id:match("^marsh:") and exit.z>3)
assert(not P.escape_point(a,{marsh(23,3),marsh(24,-3)},{},{}),"no path through strike range")
local fire={guid=30,prefab="campfire",kind="fire",x=1,z=4,radius=4}
assert(not P.escape_point(a,{pair[1],pair[2],fire},{},{}),"keep fire protection")
G.TheWorld.Pathfinder.IsClear=function() return false end
assert(not P.escape_point(a,pair,{},{}),"never cross impassable terrain")
