-- Rebuild from local entities on demand. No cached reservations across saves or worlds.
local S={}
-- One protected garden per home. Use the engine's world units, not square tiles.
-- A placed machine wins. Otherwise choose a landward axis in a stable order.
local function reserve(area,G)
    local h=area.home
    area.range=(G.TUNING and G.TUNING.FIRE_DETECTOR_RANGE) or 15
    local best,dist
    for _,p in ipairs(area.objects) do
        local d=S.d2(h.x,h.z,p)
        if p.kind=="sprinkler" and (not dist or d<dist) then best,dist=p,d end
    end
    if best then area.center=best;return end
    local map=area.map
    for _,axis in ipairs({{1,0},{0,1},{-1,0},{0,-1}}) do
        local x,z=h.x+12*axis[1],h.z+12*axis[2]
        local ok=(not map or not map.IsPassableAtPoint or map:IsPassableAtPoint(x,0,z))
            and (not area.soil or map:GetTileAtPoint(x,0,z)~=area.soil)
        for _,p in ipairs(area.objects) do
            local gap=p.kind=="gate" and 5 or p.kind=="hearth" and area.range+.5 or 3
            if S.d2(x,z,p)<gap*gap or (p.kind=="gate" and S.d2(h.x+axis[1]*6,h.z+axis[2]*6,p)<25) then
                ok=false;break
            end
        end
        if ok then area.center={x=x,z=z};return end
    end
end
local kinds={
    multiplayer_portal="gate",multiplayer_portal_moonrock="gate",
    firepit="hearth",coldfirepit="hearth",campfire="hearth",coldfire="hearth",
    researchlab="science",researchlab2="science",researchlab3="science",researchlab4="science",
    cookpot="kitchen",icebox="kitchen",zx_granary_veggie="kitchen",zx_granary_meat="kitchen",saltbox="kitchen",meatrack="kitchen",
    treasurechest="storage",tent="rest",siestahut="rest",firesuppressor="sprinkler",
    berrybush="berries",berrybush2="berries",berrybush_juicy="berries",
    grass="grass",sapling="twigs",pond="water",pond_mos="water",pond_cave="water",
    evergreen="tree",evergreen_sparse="tree",deciduoustree="tree",twiggytree="tree",
    farm_plow="field",farm_soil="field"
}
function S.kind(name) return kinds[name] end
function S.crop(k) return k=="berries" or k=="grass" or k=="twigs" end
function S.d2(x,z,p) return (x-p.x)^2+(z-p.z)^2 end
function S.read(G,E,home,entities)
    local area={home=home,objects={},map=G.TheWorld.Map,soil=G.WORLD_TILES and G.WORLD_TILES.FARMING_SOIL}
    for _,e in ipairs(entities or G.TheSim:FindEntities(home.x,0,home.z,20,nil,{"INLIMBO","FX","DECOR"})) do
        local k=kinds[e.prefab] or (e:HasTag("structure") and "building") or (e:HasTag("fire") and "hearth")
        if k and not e:HasTag("INLIMBO") and not e:HasTag("burnt") then
            local x,z=E.position(e)
            local plant=e.components and e.components.pickable
            area.objects[#area.objects+1]={x=x,z=z,kind=k,planted=plant and plant.transplanted}
        end
    end
    reserve(area,G)
    return area
end

-- Keep both the portal apron and the path from it to the middle of camp clear.
local function gate_path(x,z,g,h)
    local dx,dz=h.x-g.x,h.z-g.z
    local len=dx*dx+dz*dz
    if len<1 or len>20*20 then return false end
    local t=((x-g.x)*dx+(z-g.z)*dz)/len
    return t>=0 and t<=1 and (x-g.x-t*dx)^2+(z-g.z-t*dz)^2<2.25
end

-- FollowCamera's default 45 degree view. Keep a stable footprint even when
-- the spectator rotates the camera. Distances are conservative layout margins.
local diagonal=1/math.sqrt(2)
local function gate_view(x,z,g)
    local dx,dz=x-g.x,z-g.z
    local down=(dx+dz)*diagonal
    local across=math.abs(dx-dz)*diagonal
    if down<0 and down> -10 and across<4.5 then return nil end
    if down>=2 then return 12+math.min(down,6)-math.min(across,6)*.5 end
    if down>=-2 then return 4 end
    return 0
end

function S.fit(area,x,z,kind)
    local h=area.home
    local plot=kind=="field"
    local green=plot or S.crop(kind) or kind=="woodlot"
    local center=area.center
    if center and kind~="sprinkler" then
        local d=S.d2(x,z,center)
        if d<(plot and 4.5 or 3.5)^2 then return end
        if kind=="hearth" and d<(area.range+.5)^2 then return end
        if S.crop(kind) and d>(area.range-.5)^2 then return end
    end
    if area.soil and area.map:GetTileAtPoint(x,0,z)==area.soil then return end
    local nearest=10000
    local closest_water=10000
    local aligned=false
    local score=0
    if center and kind=="sprinkler" and S.d2(x,z,center)<.01 then score=100 end
    if center and plot and S.d2(x,z,center)<=(area.range-3)^2 then score=score+8 end
    for _,p in ipairs(area.objects) do
        local d=S.d2(x,z,p)
        local k=p.kind
        if k=="gate" then
            if d<(plot and 49 or 25) or gate_path(x,z,p,h) then return end
            if not green and kind~="sprinkler" and S.d2(h.x,h.z,p)<=12^2 then
                local visibility=gate_view(x,z,p)
                if not visibility then return end
                score=score+visibility
            end
        elseif k=="water" then
            closest_water=math.min(closest_water,d)
        else
            local spacing=3
            if k=="hearth" and green or kind=="hearth" and (S.crop(k) or k=="field") then
                spacing=6.5
            elseif k=="tree" then
                spacing=kind=="hearth" and 4 or 2.5
            elseif plot or k=="field" then
                spacing=3.8
            elseif S.crop(k) and green then
                spacing=k==kind and 2.1 or 3.4
            elseif S.crop(k) or green then
                spacing=4
            end
            if d<spacing*spacing then return end
            if k==kind and (not S.crop(k) or p.planted) then
                nearest=math.min(nearest,d)
                if d<30 and (math.abs(x-p.x)<.15 or math.abs(z-p.z)<.15) then aligned=true end
            elseif k=="sprinkler" and d<=area.range^2 then score=score+4
            elseif (k=="kitchen" and kind=="storage" or k=="storage" and kind=="kitchen") and d<=36 then
                score=score+2
            end
        end
    end
    if nearest<10000 then score=score+math.max(0,12-math.sqrt(nearest)*1.6)+(aligned and 6 or 0) end
    if plot and closest_water<10000 then score=score+math.max(0,8-math.sqrt(closest_water)*.45) end
    -- Prefer a clear cross aisle, but tolerate one axis when shore or obstacles constrain us.
    if kind~="hearth" and math.min(math.abs(x-h.x),math.abs(z-h.z))<1.25 then score=score-5 end
    return score
end

function S.sort(points)
    table.sort(points,function(a,b)
        if a.score~=b.score then return a.score>b.score end
        if a.x~=b.x then return a.x<b.x end
        return a.z<b.z
    end)
    return points
end
return S
