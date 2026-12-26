local S=require("jev_layout/space")
local B={}
-- Prefer aligned sites with room for an adjacent expansion. Retain radial
-- candidates for cramped camps. The caller still checks native recipe and fire safety.
function B.candidates(G,E,a,product,cx,cz,radius)
    local kind=S.kind(product)
    if not kind or S.crop(kind) or product=="campfire" or product=="coldfire" then return end
    local h=(a._jev_companion_places or {}).home
    if not h or not h.x or not h.z or S.d2(cx,cz,h)>144 then h={x=cx,z=cz} end
    local area=S.read(G,E,h)
    local out={}
    local function add(x,z,grid)
        local r=(x-cx)^2+(z-cz)^2
        if r<3.99 or r>radius*radius+.001 or not E.valid_point(a,x,z,20) then return end
        local fit=S.fit(area,x,z,kind)
        if not fit then return end
        local dist=math.sqrt(S.d2(x,z,h))
        local goal=kind=="hearth" and 2 or kind=="rest" and 6 or 4.5
        local score=fit-math.abs(dist-goal)*1.5+(grid and 6 or 0)
        if area.center and kind~="hearth" and kind~="sprinkler" then
            -- Keep the outer growing side open for full blocks.
            local toward=(x-h.x)*(area.center.x-h.x)+(z-h.z)*(area.center.z-h.z)
            if toward>36 then score=score-20 end
        end
        if grid and (kind=="kitchen" or kind=="storage" or kind=="science") then
            for _,d in ipairs({{3,0},{-3,0},{0,3},{0,-3}}) do
                local xx,zz=x+d[1],z+d[2]
                if E.valid_point(a,xx,zz,20) and S.fit(area,xx,zz,kind) then score=score+.6 end
            end
        end
        out[#out+1]={x=x,z=z,score=score}
    end
    if kind=="sprinkler" and area.center then add(area.center.x,area.center.z,true) end
    local gx,gz=math.floor((cx-h.x)/3+.5),math.floor((cz-h.z)/3+.5)
    for i=gx-3,gx+3 do for j=gz-3,gz+3 do add(h.x+i*3,h.z+j*3,true) end end
    for _,d in ipairs({2,2.5,3,4,5,6,7,8}) do
        if d<=radius then for n=0,11 do
            add(cx+math.cos(n*math.pi/6)*d,cz+math.sin(n*math.pi/6)*d,false)
        end end
    end
    return S.sort(out)
end
return B
