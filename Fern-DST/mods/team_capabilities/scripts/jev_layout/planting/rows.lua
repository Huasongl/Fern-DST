local S=require("jev_layout/space")
local R={}
-- Each block is a two by two square. Complete an open block before expanding.
-- Re-evaluate occupancy every action, so another player's placement is respected.
local offsets={{0,0},{1,0},{0,1},{1,1}}
function R.sites(area,prefab,cx,cz,radius)
    local h,c=area.home,area.center
    local kind=S.kind(prefab:gsub("^dug_",""))
    local out={}
    if not S.crop(kind) then return out end
    -- A firepit at the home anchor can block every future sprinkler site.
    -- In that case try the four garden orientations without faking a sprinkler.
    local dx,dz=1,0
    if c then dx,dz=c.x-h.x,c.z-h.z end
    local n=math.sqrt(dx*dx+dz*dz)
    if n<.01 then dx,dz=1,0 else dx,dz=dx/n,dz/n end
    local function block(u,v,preference)
        local points,planted={},0
        for i,off in ipairs(offsets) do
            local a,b=u+off[1]*2.25,v+off[2]*2.25
            local x,z=h.x+dx*a-dz*b,h.z+dz*a+dx*b
            local r=S.d2(x,z,h)
            local passable=not area.map or not area.map.IsPassableAtPoint or area.map:IsPassableAtPoint(x,0,z)
            local fit=passable and r>=49 and r<=144 and S.fit(area,x,z,kind)
            if fit then
                points[#points+1]={x=x,z=z,score=fit+preference-i*.1}
            else
                for _,p in ipairs(area.objects) do
                    if p.planted and p.kind==kind and S.d2(x,z,p)<.09 then planted=planted+1;break end
                end
            end
        end
        if planted+#points==4 then
            for _,p in ipairs(points) do
                if not radius or (p.x-cx)^2+(p.z-cz)^2<=radius*radius then
                    p.remaining=4-planted
                    p.score=p.score+100*planted
                    out[#out+1]=p
                end
            end
        end
    end
    for _=1,c and 1 or 4 do
        for _,side in ipairs({1,-1}) do
            local function origin(v) return side==1 and v or -v-2.25 end
            block(6.8,origin(2.5),kind=="berries" and 40 or 0)
            block(2,origin(7),kind=="grass" and side*20 or kind=="twigs" and -side*20 or 0)
            block(5.5,origin(5.5),kind=="grass" and side*10 or kind=="twigs" and -side*10 or 0)
        end
        if not c then dx,dz=-dz,dx end
    end
    -- A shore, field or portal can remove a whole side. Slide a complete
    -- block rather than filling individual gaps between other crops.
    if #out==0 then
        -- With no fixed axis a single full grid covers all four rotations.
        local lo,hi=-1,8
        if not c then lo,hi=-10,8 end
        for i=lo,hi do for j=(c and -9 or -10),(c and 7 or 8) do
            block(1.125*i,1.125*j,-10)
        end end
    end
    return S.sort(out)
end

-- Reforestation is separate from the food garden and never takes its slots.
function R.woodlot(area,cx,cz,radius)
    local out,h,c={},area.home,area.center
    if not c then return out end
    for i=-4,4 do for j=-4,4 do
        local x,z=h.x+3*i,h.z+3*j
        local d=S.d2(x,z,h)
        if d>=64 and d<=144 and S.d2(x,z,c)>(area.range+2)^2
                and (x-cx)^2+(z-cz)^2<=radius^2 then
            local fit=S.fit(area,x,z,"woodlot")
            if fit then out[#out+1]={x=x,z=z,score=fit+d*.01} end
        end
    end end
    return S.sort(out)
end
return R
