-- Rebuild from local entities on demand. No cached reservations across saves or worlds.
local S={}
local kinds={
    multiplayer_portal="gate",multiplayer_portal_moonrock="gate",
    firepit="hearth",coldfirepit="hearth",campfire="hearth",coldfire="hearth",
    researchlab="science",researchlab2="science",researchlab3="science",researchlab4="science",
    cookpot="kitchen",icebox="kitchen",saltbox="kitchen",meatrack="kitchen",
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

function S.fit(area,x,z,kind)
    local h=area.home
    local plot=kind=="field"
    local green=plot or S.crop(kind)
    if area.soil and area.map:GetTileAtPoint(x,0,z)==area.soil then return end
    local nearest=10000
    local closest_water=10000
    local aligned=false
    local score=0
    for _,p in ipairs(area.objects) do
        local d=S.d2(x,z,p)
        local k=p.kind
        if k=="gate" then
            if d<(plot and 49 or 25) or gate_path(x,z,p,h) then return end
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
                spacing=2.1
            elseif S.crop(k) or green then
                spacing=4
            end
            if d<spacing*spacing then return end
            if k==kind and (not S.crop(k) or p.planted) then
                nearest=math.min(nearest,d)
                if d<30 and (math.abs(x-p.x)<.15 or math.abs(z-p.z)<.15) then aligned=true end
            elseif k=="sprinkler" and d<=225 then score=score+4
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
