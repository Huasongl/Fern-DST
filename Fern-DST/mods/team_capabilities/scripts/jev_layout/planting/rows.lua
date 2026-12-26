local S=require("jev_layout/space")
local R={}
-- Fill short, matching rows before starting a new one. Keep the inner
-- workshop clear; any quadrant can be used if ground or access changes.
function R.sites(area,prefab,cx,cz,radius)
    local h=area.home
    local kind=S.kind(prefab:gsub("^dug_",""))
    local out={}
    if not S.crop(kind) then return out end
    for i=-5,5 do for j=-5,5 do
        local dx,dz=2.25*i,2.25*j
        local x,z=h.x+dx,h.z+dz
        local r=dx*dx+dz*dz
        if r>=49 and r<=144 and (not radius or (x-cx)^2+(z-cz)^2<=radius*radius) then
            local fit=S.fit(area,x,z,kind)
            if fit then
                -- Soft tie-breaks separate plant types without fixing a quadrant.
                local row=kind=="berries" and dz or kind=="grass" and -dx or -dz
                local score=fit+row*.22-math.abs(math.sqrt(r)-9)*.7
                out[#out+1]={x=x,z=z,score=score}
            end
        end
    end end
    return S.sort(out)
end
return R
