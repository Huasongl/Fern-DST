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
G.TheWorld.Pathfinder.IsClear=function(_,x,y,z,tx,ty,tz) return tx<0 and tz==0 end
assert(choose(hint).x<0,"retreat when both sides are blocked")
G.TheWorld.Pathfinder.IsClear=yes
enemy.prefab="hound"
assert(choose(hint).id==direct.id,"keep other escape tactics")
