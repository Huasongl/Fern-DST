local S=require("jev_layout/space")
local P={}
-- Native fields occupy four-unit tiles. Prefer neighboring fields and shorter water trips.
function P.score(area,x,z,map)
    local score=S.fit(area,x,z,"field")
    if not score then return end
    if area.soil then
        for _,d in ipairs({{4,0},{-4,0},{0,4},{0,-4}}) do
            if map:GetTileAtPoint(x+d[1],0,z+d[2])==area.soil then score=score+5 end
        end
    end
    return score-math.abs(math.sqrt(S.d2(x,z,area.home))-8)*.5
end
return P
