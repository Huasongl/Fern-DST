-- Local server facts only: terrain samples, safe short legs and hazards.
-- No world-wide entity scan, resource search policy or model calls here.
local M={}
local CELL=4
local MIN_LEG_SQ=3^2
local MAX_LEG_SQ=20^2
local ARRIVAL_RADIUS=.5
local POI_PREFABS={
    pigking="landmark",pighouse="settlement",mermhouse="settlement",
    wormhole="portal",cave_entrance="portal",cave_entrance_open="portal",
    multiplayer_portal="portal",multiplayer_portal_moonrock="portal",
    beefalo="herd",pond="resource",pond_mos="resource",pond_cave="resource",
    walrus_camp="camp",beehive="nest",wasphive="nest",spiderden="nest",
    catcoonden="nest",tallbirdnest="nest",statueglommer="landmark",
    blue_mushroom="resource",green_mushroom="resource",
    pighead="resource",resurrectionstone="landmark",moonbase="landmark",oasis_lake="landmark",
}
local function key(gx,gz) return tostring(gx)..":"..tostring(gz) end
local function grid(value) return math.floor(value/CELL+.5) end
local function finite(v) return type(v)=="number" and v==v and math.abs(v)<100000 end
-- Match the server weather gate. A normal shower alone is not frog rain.
function M.frog_rain(G)
    local w=G.TheWorld
    local s=w and w.state
    local t=G.TUNING
    if not (w and w.components and w.components.frograin and s and s.isspring and s.israining
        and t and t.FROG_RAIN_PRECIPITATION and t.FROG_RAIN_MOISTURE) then return false end
    local overrides=w.topology and w.topology.overrides
    return not (overrides and overrides.frograin=="never")
        and (s.precipitationrate or 0)>t.FROG_RAIN_PRECIPITATION
        and (s.moistureceil or 0)>t.FROG_RAIN_MOISTURE
end
function M.new(G,E)
    local resource_radius=E.resource_radius or math.min(20,E.scan_radius or 20)
    -- Tile ids can be remapped by the world. Only label already sampled tiles.
    local tile_ids={}
    local tiles=G.WORLD_TILES or G.GROUND or {}
    for _,key in ipairs({"ROCKY","SAVANNA","GRASS","FOREST","DECIDUOUS"}) do
        if type(tiles[key])=="number" then tile_ids[key]=tiles[key] end
    end
    local P={}
    -- Bishops can acquire at 12. Break contact before resuming a gathering leg.
    function P.bishop_radius(prefab)
        if prefab=="bishop" or prefab=="bishop_nightmare" then return 18 end
    end
    -- Red bees have the killer tag, not necessarily hostile/monster. Allow
    -- two units for steering before a ten-unit retreat, even between scans.
    function P.bee_radius(a,e)
        local c=e.components or {}
        if e.prefab~="killerbee" or not c.combat or (c.health and c.health:IsDead()) then return end
        local leader=c.follower and c.follower.leader
        if leader and leader:HasTag("player") then return end
        local skills=a.components.skilltreeupdater
        if c.combat.target~=a and skills and skills:IsActivated("wormwood_bugs") then return end
        return 12
    end
    local function supported()
        return G.TheWorld and G.TheWorld.Pathfinder and G.TheWorld.Pathfinder.IsClear~=nil
    end
    local function land(x,z)
        local map=G.TheWorld.Map
        return map:IsPassableAtPoint(x,0,z) and map:IsAboveGroundAtPoint(x,0,z)
    end
    function P.frog_alert(a,entities)
        local x,z=E.position(a)
        local count=0
        for _,e in ipairs(entities) do
            if e.prefab=="frog" and e:IsValid() then
                local c=e.components or {}
                local ex,ez=E.position(e)
                if not (c.health and c.health:IsDead()) and (ex-x)^2+(ez-z)^2<=12^2 then
                    count=count+1
                end
            end
        end
        return count>=10 or M.frog_rain(G),count
    end
    local function hazards(a,entities,retreat)
        local alert,count=P.frog_alert(a,entities)
        local result={}
        for _,e in ipairs(entities) do
            if e:IsValid() and e~=a then
                local c=e.components or {};local kind,radius
                if e:HasTag("fire") or c.burnable and c.burnable:IsBurning() then
                    -- A fueled stone pit is an anchor, not a spreading wildfire.
                    -- Leave other fires and the separate temperature checks intact.
                    if not (e.prefab=="firepit" and c.fueled and c.fueled.IsEmpty
                            and not c.fueled:IsEmpty() and c.burnable and c.burnable:IsBurning()) then
                        kind="fire"
                    end
                elseif retreat and (e.prefab=="spiderden" or e.prefab=="spider" or e.prefab=="spider_warrior")
                    and not e:HasTag("burnt") and not (c.health and c.health:IsDead()) then
                    kind,radius="hostile",e.prefab=="spiderden" and 13 or 9
                elseif e.prefab=="killerbee" then
                    radius=P.bee_radius(a,e)
                    if radius then kind="hostile" end
                elseif e.prefab=="wasphive" then
                    if not e:HasTag("burnt") and not (c.health and c.health:IsDead()) then
                        kind,radius="hostile",12
                    end
                elseif e.prefab=="frog" then
                    if not (c.health and c.health:IsDead()) and (alert or c.combat and c.combat.target==a) then
                        kind="hostile"
                    end
                elseif e.prefab=="tallbirdnest" then
                    if not (E.clear_bird_nest and E.clear_bird_nest(a,e)) then kind="hostile" end
                elseif not (c.health and c.health:IsDead()) and not e:HasTag("player") and not (E.passive_shadow and E.passive_shadow(a,e)) and (e:HasTag("hostile") or e:HasTag("monster") or P.bishop_radius(e.prefab) or c.combat and c.combat.target==a) then kind="hostile" end
                if kind then
                    local x,z=E.position(e)
                    result[#result+1]={guid=e.GUID,prefab=e.prefab,kind=kind,x=x,z=z,radius=radius or (kind=="fire" and 4) or P.bishop_radius(e.prefab) or 8}
                    if #result>=24 then break end
                end
            end
        end
        return result,count
    end
    local function clear_hazards(ax,az,x,z,dangers,escaping)
        local dx,dz=x-ax,z-az;local length=dx*dx+dz*dz
        for _,h in ipairs(dangers) do
            local hx,hz=ax-h.x,az-h.z
            local radius_sq=h.radius*h.radius
            local outward=hx*dx+hz*dz
            if hx*hx+hz*hz<radius_sq then
                -- Leave enough room to exit even with the native arrival tolerance.
                local exit_radius=h.radius+ARRIVAL_RADIUS
                if outward<0 or (not escaping and (x-h.x)^2+(z-h.z)^2<exit_radius^2) then return false end
            else
                local t=length>0 and math.max(0,math.min(1,-outward/length)) or 0
                if (hx+t*dx)^2+(hz+t*dz)^2<radius_sq then return false end
            end
        end
        return true
    end
    -- A melee dodge is shorter than a routing cell. Its caller checks land
    -- and the pathfinder, but must still avoid fire and nearby hazards.
    function P.clear_dodge(a,point,entities)
        local x,z=E.position(a)
        return clear_hazards(x,z,point.x,point.z,hazards(a,entities,true),true)
    end
    local function segment(a,x,z,dangers,escaping)
        local ax,az=E.position(a)
        if not finite(x) or not finite(z) then return false end
        local distance_sq=(x-ax)^2+(z-az)^2
        if distance_sq<MIN_LEG_SQ or distance_sq>MAX_LEG_SQ or not clear_hazards(ax,az,x,z,dangers,escaping) then return false end
        local steps=math.ceil(math.sqrt(distance_sq)/2)
        for i=0,steps do if not land(ax+(x-ax)*i/steps,az+(z-az)*i/steps) then return false end end
        return G.TheWorld.Pathfinder:IsClear(ax,0,az,x,0,z,a.components.locomotor.pathcaps)==true
    end
    -- Sample only local plants. A countdown is a revisit hint, never a pick target.
    local renewable={berrybush=true,berrybush2=true,berrybush_juicy=true,grass=true,sapling=true}
    local function plants(entities,px,pz)
        local rows={}
        local day=G.TUNING and G.TUNING.TOTAL_DAY_TIME
        for _,e in ipairs(entities) do
            local p=renewable[e.prefab] and e:IsValid() and e.components and e.components.pickable
            if p then
                local x,z=E.position(e)
                local d=(x-px)^2+(z-pz)^2
                if d<=resource_radius^2 then
                    local status,left="unknown",nil
                    local w=e.components.witherable
                    if e:HasTag("burnt") or (e.components.burnable and e.components.burnable:IsBurning()) then
                        status="burnt"
                    elseif w and w:IsWithered() then status="withered"
                    elseif p:IsBarren() then status="barren"
                    elseif p:CanBePicked() and p.caninteractwith and not p:IsStuck() then status="ripe"
                    elseif p.paused then status="paused"
                    elseif p.useexternaltimer then
                        if p.getregentimertime then left=p.getregentimertime(e) end
                    elseif p.targettime then left=p.targettime-E.now() end
                    local entry={guid=e.GUID,prefab=e.prefab,x=math.floor(x*100+.5)/100,
                        z=math.floor(z*100+.5)/100,cycles=p.cycles_left,d=d}
                    if finite(left) and left>0 and day and day>0 then
                        status="growing"
                        entry.days=math.ceil(left/day*1000)/1000
                    end
                    entry.status=status
                    rows[#rows+1]=entry
                end
            end
        end
        table.sort(rows,function(a,b) return a.d<b.d end)
        local complete=#rows<=24
        while #rows>24 do rows[#rows]=nil end
        for _,r in ipairs(rows) do r.d=nil end
        return rows,complete and resource_radius or nil
    end

    -- Host's native explored mask includes shared reveals when available.
    -- Extra terrain cannot authorize an action or reveal unseen entities.
    local function map_edge(player,gx,gz)
        if not (player and player.CanSeePointOnMiniMap and player.player_classified
                and player.player_classified.MapExplorer) then return end
        local rows={}
        for i=-5,5 do
            for j=-5,5 do
                if math.max(math.abs(i),math.abs(j))==5 then
                    local x,z=(gx+i)*CELL,(gz+j)*CELL
                    if player:CanSeePointOnMiniMap(x,0,z) then
                        rows[#rows+1]={gx=gx+i,gz=gz+j,land=land(x,z)}
                    end
                end
            end
        end
        return rows
    end
    -- Catching a fish does not reset an already-running replenish timer.
    local function fish_window(e,row)
        local f=e.components and e.components.fishable
        if not f then return end
        if finite(f.fishleft) then row.fish_left=math.max(0,f.fishleft) end
        row.frozen=e.frozen==true or f.frozen==true
        local task=f.respawntask
        local due=task and task.NextTime and task:NextTime()
        if type(due)=="number" and finite(due-E.now()) then
            row.fish_seconds=math.max(0,math.ceil(due-E.now()))
        end
    end
    -- Replenishing the pond and emerging onto land are separate timers.
    local function frog_window(e,row)
        local sp=e.components and e.components.childspawner
        if not sp or sp.childname~="frog" then return end
        row.frozen=e.frozen==true
        row.frogs_out=sp.numchildrenoutside or 0
        row.frogs_in=sp.childreninside or 0
        row.spawning=sp.spawning==true and not row.frozen
        local function remaining(name,local_time)
            if not sp.useexternaltimer then return local_time end
            local timers=e.components.worldsettingstimer
            if timers and timers.GetTimeLeft then return timers:GetTimeLeft(name) end
        end
        if row.spawning and row.frogs_in>0 then
            local t=remaining("ChildSpawner_SpawnPeriod",sp.timetonextspawn)
            if finite(t) and t>=0 then row.spawn_seconds=math.ceil(t) end
        end
        if sp.regening and not row.frozen then
            local t=remaining("ChildSpawner_RegenPeriod",sp.timetonextregen)
            if finite(t) and t>=0 then row.regen_seconds=math.ceil(t) end
        end
    end
    -- Safe routing starts before aggro. Keep separate from hostile entities:
    -- a stationary bank must never trigger combat or block the only way out.
    local function pond_risks(entities)
        local ponds,frogs,risks={},{},{}
        local winter=G.TheWorld.state and G.TheWorld.state.iswinter
        for _,e in ipairs(entities) do
            if (e.prefab=="pond" or e.prefab=="frog") and e:IsValid() then
                local x,z=E.position(e)
                local h=e.components and e.components.health
                if e.prefab=="pond" and not winter then
                    ponds[#ponds+1]={x=x,z=z,r=14}
                elseif e.prefab=="frog" and not (h and h:IsDead()) then
                    frogs[#frogs+1]={x=x,z=z,r=7}
                end
            end
        end
        local function mark(group,span)
            for _,p in ipairs(group) do
                local n=0
                for _,q in ipairs(group) do
                    if (p.x-q.x)^2+(p.z-q.z)^2<=span^2 then n=n+1 end
                end
                if n>=3 then
                    for _,q in ipairs(group) do
                        if not q.mark and (p.x-q.x)^2+(p.z-q.z)^2<=span^2 then
                            q.mark=true
                            risks[#risks+1]=q
                        end
                    end
                end
            end
        end
        mark(ponds,16)
        mark(frogs,10)
        return risks
    end
    local function pond_exit(ax,az,x,z,risks)
        local dx,dz=x-ax,z-az
        local len=dx*dx+dz*dz
        local initial,closest,finish=math.huge,math.huge,math.huge
        for _,p in ipairs(risks) do
            local rx,rz=ax-p.x,az-p.z
            local t=len>0 and math.max(0,math.min(1,-(rx*dx+rz*dz)/len)) or 0
            initial=math.min(initial,math.sqrt(rx^2+rz^2)-p.r)
            closest=math.min(closest,math.sqrt((rx+t*dx)^2+(rz+t*dz)^2)-p.r)
            finish=math.min(finish,math.sqrt((x-p.x)^2+(z-p.z)^2)-p.r)
        end
        return closest>=math.min(0,initial)-.0001 and (initial>=0 or finish>initial)
    end
    function P.observe(a,entities,player)
        if not supported() then return end
        local px,pz=E.position(a);local gx,gz=grid(px),grid(pz);local now=E.now()
        local cache=a._jev_companion_terrain
        if not cache or cache.gx~=gx or cache.gz~=gz or now-cache.at>=2 then
            cache={gx=gx,gz=gz,at=now,cells={},points={}}
            for dx=-4,4 do for dz=-4,4 do
                local x,z=(gx+dx)*CELL,(gz+dz)*CELL
                if (x-px)^2+(z-pz)^2<=MAX_LEG_SQ then
                    local row={gx=gx+dx,gz=gz+dz,land=land(x,z)}
                    if G.TheWorld.Map.GetTileAtPoint then row.tile=G.TheWorld.Map:GetTileAtPoint(x,0,z) end
                    if row.land and G.TheWorld.Map.GetTopologyIDAtPoint then
                        local topology=G.TheWorld.Map:GetTopologyIDAtPoint(x,0,z)
                        if type(topology)=="string" and topology~="" then
                            row.node_id=topology
                            row.room_type=topology:match("([^:]+)$")
                        end
                    end
                    if row.land and row.tile and row.tile==tiles.ROAD then
                        row.road=true
                        row.road_kind="cobblestone"
                    elseif row.land and G.RoadManager and G.RoadManager.IsOnRoad and G.RoadManager:IsOnRoad(x,0,z) then
                        row.road=true
                        row.road_kind="trail"
                    end
                    cache.cells[#cache.cells+1]=row
                end
            end end
            cache.map_edge=map_edge(player,gx,gz)
            local ids={}
            for _,radius in ipairs({16,8,4}) do for n=0,7 do
                local x,z=grid(gx*CELL+math.cos(n*math.pi/4)*radius)*CELL,grid(gz*CELL+math.sin(n*math.pi/4)*radius)*CELL
                local id=key(grid(x),grid(z))
                if not ids[id] and segment(a,x,z,{}) then
                    ids[id]=true;cache.points[#cache.points+1]={id=id,x=x,z=z}
                end
            end end
            a._jev_companion_terrain=cache
        end
        local risks=pond_risks(entities)
        local dangers,frogs=hazards(a,entities);local points={};local walkable=0
        for _,p in ipairs(cache.points) do
            local distance_sq=(p.x-px)^2+(p.z-pz)^2
            if distance_sq>=MIN_LEG_SQ and distance_sq<=MAX_LEG_SQ then
                walkable=walkable+1
                if clear_hazards(px,pz,p.x,p.z,dangers) then
                    -- Do not mutate the cached geometry, or turn a risk into a wall.
                    if pond_exit(px,pz,p.x,p.z,risks) then
                        points[#points+1]=p
                    else
                        points[#points+1]={x=p.x,z=p.z,id=p.id,pond_risk=true}
                    end
                end
            end
        end
        local pois,seen_poi={},{}
        for _,e in ipairs(entities) do
            if e:IsValid() and e~=a then
                local kind=POI_PREFABS[e.prefab]
                -- A led or tame animal passing camp is not a new wild herd.
                if e.prefab=="beefalo" and e.components then
                    local c=e.components
                    if (c.follower and c.follower.leader) or (c.domesticatable and
                        (c.domesticatable:IsDomesticated() or c.domesticatable:GetDomestication()>0)) then kind=nil end
                end
                if kind then
                    local ex,ez=E.position(e)
                    local dedup=e.prefab=="beefalo" and ("beefalo:"..grid(ex)..":"..grid(ez)) or e.GUID
                    if not seen_poi[dedup] then
                        seen_poi[dedup]=true
                        pois[#pois+1]={guid=e.GUID,prefab=e.prefab,kind=kind,
                            x=math.floor(ex*100+.5)/100,z=math.floor(ez*100+.5)/100}
                        if e.prefab=="blue_mushroom" or e.prefab=="green_mushroom" then
                            local row=pois[#pois]
                            row.open_phase=e.prefab=="blue_mushroom" and "night" or "dusk"
                            local p=e.components and e.components.pickable
                            if p and p.CanBePicked then
                                row.harvestable=not not (p.caninteractwith and p:CanBePicked())
                                if p.canbepicked==false then row.depleted=true end
                            end
                        elseif e.prefab=="spiderden" then
                            local c=e.components or {}
                            local row=pois[#pois]
                            row.stage=(e.data and e.data.stage) or (c.growable and c.growable.stage)
                            row.health=c.health and c.health.currenthealth
                            row.guards_inside=c.childspawner and c.childspawner.childreninside
                        elseif e.prefab=="pond" then
                            frog_window(e,pois[#pois])
                            fish_window(e,pois[#pois])
                        end
                        if #pois>=12 then break end
                    end
                end
            end
        end
        local growth,complete_radius=plants(entities,px,pz)
        return {cell_size=CELL,tile_ids=tile_ids,radius=20,resource_radius=resource_radius,observed_at=now,cells=cache.cells,points=points,
            growth=growth,growth_radius=complete_radius,map_edge=cache.map_edge,
            hazards=dangers,nearby_frogs=frogs,pond_risk=#risks>0 or nil,walkable_points=walkable,pois=pois}
    end
    -- A swarm can close every strictly outward heading. Only relax the
    -- exclusion circles of the swarm already surrounding us. Keep all other
    -- segment checks, including new bees, nests, fire, land and pathfinding.
    local spiders={spider=true,spider_warrior=true}
    local function swarm_gap(a,x,z,dangers,escape,kind,risks,jammed)
        local swarm,hard={},{}
        for _,h in ipairs(dangers) do
            if (h.prefab==kind or kind=="spider" and spiders[h.prefab])
                    and h.kind~="fire" and (x-h.x)^2+(z-h.z)^2<h.radius^2 then
                swarm[#swarm+1]=h
            else
                hard[#hard+1]=h
            end
        end
        if #swarm==0 then return end
        local best,score
        for i=0,15 do
            local dx,dz=math.cos(i*math.pi/8),math.sin(i*math.pi/8)
            for _,length in ipairs({16,8,4}) do
                local px,pz=x+dx*length,z+dz*length
                local gap,exit,near=math.huge,math.huge,0
                for _,h in ipairs(swarm) do
                    local rx,rz=h.x-x,h.z-z
                    local t=math.min(length,math.max(0,rx*dx+rz*dz))
                    local d=math.sqrt((rx-t*dx)^2+(rz-t*dz)^2)
                    -- Never steer straight through a pursuer. When already in
                    -- contact require a tangent or an outward step.
                    if t>1e-6 and d<1.5 then gap=-1;break end
                    gap=math.min(gap,d)
                    near=near+math.max(0,4-d)
                    exit=math.min(exit,math.sqrt((px-h.x)^2+(pz-h.z)^2))
                end
                if gap>=0 and exit>1.5 and not jammed(px,pz) and segment(a,px,pz,hard,true) then
                    local rank=4*gap-near+math.min(exit,14)+length*.1
                    if not pond_exit(x,z,px,pz,risks) then rank=rank-50 end
                    if escape and escape.gap_heading==i then rank=rank+.75 end
                    if not score or rank>score then
                        score=rank
                        local prefix=kind=="frog" and "frog_gap:" or kind=="spider" and "spider_gap:" or "bee_gap:"
                        best={x=px,z=pz,id=prefix..i..":"..length,heading=i}
                    end
                end
            end
        end
        if best and escape then escape.gap_heading=best.heading end
        return best
    end
    -- Use a visible unclaimed pair, never a stale map marker. Aim beyond
    -- the cows and avoid doubling back through the pursuing hounds.
    local function wild_cow(e)
        local c=e.components or {}
        local d=c.domesticatable
        return e.prefab=="beefalo" and e:IsValid() and not e:HasTag("baby")
            and not e:HasTag("aggro") and not e:HasTag("hitched") and not e:HasTag("companion")
            and not e._jev_companion_owner and e.GetIsInMood and not e:GetIsInMood()
            and c.health and not c.health:IsDead() and c.combat and not c.combat.target
            and d and not d:IsDomesticated() and d:GetDomestication()==0
            and c.follower and not c.follower.leader and not c.follower:GetLeader()
            and c.rideable and not c.rideable:IsSaddled() and not c.rideable:GetRider()
            and not (c.writeable and c.writeable:IsWritten())
    end
    function P.herd_exit(a,threats,entities,escape)
        local chased=false
        for _,t in ipairs(threats) do
            if t.prefab~="hound" then return end
            if t.targeting_buddy then chased=true end
        end
        if not chased then return end
        local cows={}
        for _,e in ipairs(entities) do
            if wild_cow(e) then cows[#cows+1]=e end
        end
        if #cows<2 then return end
        local dangers=hazards(a,entities,true)
        for _,t in ipairs(threats) do dangers[#dangers+1]=t end
        local x,z=E.position(a)
        local best,rank
        for i,e in ipairs(cows) do
            local ex,ez=E.position(e)
            for j=i+1,#cows do
                local bx,bz=E.position(cows[j])
                local dx,dz=(bx+ex)*.5-x,(bz+ez)*.5-z
                local dist=math.sqrt(dx*dx+dz*dz)
                if (ex-bx)^2+(ez-bz)^2<=100 and dist>1 and dist<=20 then
                    local step=math.min(19,dist+5)
                    local px,pz=x+dx*step/dist,z+dz*step/dist
                    local forward=not escape or not escape.herd_dx or dx*escape.herd_dx+dz*escape.herd_dz>0
                    if forward and (not rank or dist<rank) and segment(a,px,pz,dangers,true) then
                        best={x=px,z=pz,id="herd:"..e.GUID..":"..cows[j].GUID,herd=true}
                        rank=dist
                    end
                end
            end
        end
        if best and escape then escape.herd_dx,escape.herd_dz=best.x-x,best.z-z end
        return best
    end
    function P.escape_point(a,threats,entities,escape)
        local refuge=P.herd_exit(a,threats,entities,escape)
        if refuge then return refuge end
        local data=P.observe(a,entities)
        if not data then return end
        if escape and not escape.fire then data.hazards=hazards(a,entities,true) end
        -- A character between burning vegetation and a working campfire
        -- may have no grid direction that increases both distances. During
        -- actual fire contact, allow a side exit around the cooker's centre.
        if escape and escape.fire and a.components.health and a.components.health.takingfiredamage then
            local ax,az=E.position(a)
            for _,h in ipairs(data.hazards) do
                if h.kind=="fire" and h.prefab=="campfire" then
                    local dist=math.sqrt((ax-h.x)^2+(az-h.z)^2)
                    if dist<h.radius then
                        for _,e in ipairs(entities) do
                            local c=e.GUID==h.guid and e.components
                            if c and c.fueled and c.fueled.IsEmpty and not c.fueled:IsEmpty()
                                and c.burnable and c.burnable:IsBurning() then
                                h.radius=math.min(.6,dist*.8)
                                break
                            end
                        end
                    end
                end
            end
        end
        local included={}
        for _,h in ipairs(data.hazards) do included[h.guid]=true end
        for _,h in ipairs(threats) do
            if not included[h.guid] then data.hazards[#data.hazards+1]=h end
        end
        local function clearance(x,z)
            local distance_sq=math.huge
            for _,h in ipairs(threats) do distance_sq=math.min(distance_sq,(x-h.x)^2+(z-h.z)^2) end
            return distance_sq
        end
        local x,z=E.position(a)
        local function jammed(px,pz)
            -- Changing just the distance along a stalled ray leaves us in the same trap.
            for _,v in ipairs(escape and escape.failed_exits or {}) do
                local dx,dz=px-x,pz-z
                if dx*v.dx+dz*v.dz > .94*math.sqrt(dx*dx+dz*dz) then return true end
            end
            local t=escape and escape.tree
            if t then
                for _,p in ipairs(t.blocked) do
                    if p.until_time>t.seen and (px-p.x)^2+(pz-p.z)^2<3^2 then return true end
                end
            end
            return false
        end
        local start=clearance(x,z)
        local risks=pond_risks(entities)
        local fallback,fallback_score=nil,start
        local best,score=nil,start
        local goal=escape and escape.goal
        local clearance_goal=12
        local detour,value,side,bee_flank
        local shadow_flank=goal and #threats>0
        for _,h in ipairs(threats) do
            if h.prefab~="crawlinghorror" and h.prefab~="terrorbeak" then shadow_flank=false;break end
        end
        local dx,dz,length
        if goal then
            for _,h in ipairs(threats) do
                local radius=P.bishop_radius(h.prefab)
                if radius then
                    -- Retreat first. A ranged pursuer may keep its target past
                    -- the initial aggro distance, even while moving away.
                    if h.targeting_buddy or (x-h.x)^2+(z-h.z)^2<radius^2 then goal=nil;break end
                    clearance_goal=radius+4
                elseif h.prefab=="killerbee" then
                    if h.targeting_buddy then goal=nil;break end
                    bee_flank=true
                    clearance_goal=math.max(clearance_goal,14)
                elseif not shadow_flank and h.prefab~="knight" and h.prefab~="rook" then goal=nil;break end
            end
        end
        if goal then
            dx,dz=goal.x-x,goal.z-z
            length=math.sqrt(dx*dx+dz*dz)
        end
        for _,point in ipairs(a._jev_companion_terrain.points) do
            local distance=clearance(point.x,point.z)
            if distance>start and not jammed(point.x,point.z) and segment(a,point.x,point.z,data.hazards,true) then
                local clear=pond_exit(x,z,point.x,point.z,risks)
                if distance>fallback_score then fallback,fallback_score=point,distance end
                if clear and distance>score then best,score=point,distance end
                if clear and goal and length>ARRIVAL_RADIUS and distance>=clearance_goal^2 then
                    local px,pz=point.x-x,point.z-z
                    local cross=dx*pz-dz*px
                    local turn=cross>0 and 1 or (cross<0 and -1 or 0)
                    local progress=length-math.sqrt((dx-px)^2+(dz-pz)^2)
                    local rank=progress+.25*math.min(20,math.sqrt(distance))
                    if escape.side and turn==-escape.side then rank=rank-4 end
                    -- Reward lateral clearance over a short backward step.
                    -- With no real flank available, use the full retreat.
                    local lateral=math.abs(cross)/length
                    if bee_flank then rank=rank+.25*math.min(12,lateral) end
                    if (not bee_flank or lateral>=4) and (not value or rank>value) then
                        detour,value,side=point,rank,turn
                    end
                end
            end
        end
        if detour and side~=0 then escape.side=side end
        if detour or best or fallback then return detour or best or fallback end
        -- A stationary tentacle has a smaller strike radius than the ordinary
        -- eight-unit planning buffer. Only after all standard exits fail, try
        -- gaps between the outer buffers. Keep a full unit beyond attack range,
        -- never close on a tentacle already inside that margin, and never relax
        -- terrain, path, fire or other monster constraints.
        for _,h in ipairs(threats) do
            if h.prefab=="tentacle" then
                local inner=((G.TUNING or {}).TENTACLE_ATTACK_DIST or 4)+1
                local guards={}
                for _,v in ipairs(data.hazards) do
                    if v.prefab=="tentacle" and v.kind~="fire" then
                        guards[#guards+1]={x=v.x,z=v.z,radius=inner}
                    else guards[#guards+1]=v end
                end
                for i=0,31 do
                    local angle=i*math.pi/16
                    for _,step in ipairs({12,8,5,3.25}) do
                        local px,pz=x+step*math.cos(angle),z+step*math.sin(angle)
                        local d=clearance(px,pz)
                        if d>score and segment(a,px,pz,guards,true) then
                            best,score={x=px,z=pz,id="marsh:"..i..":"..step},d
                        end
                    end
                end
                if best then return best end
                break
            end
        end
        -- At shore the grid can miss a narrow strip of walkable ground.
        -- Try off-grid bearings for a pursuing treeguard. Reuse *all*
        -- terrain, path and segment clearance tests, including other threats.
        for _,h in ipairs(threats) do
            if (h.prefab=="leif" or h.prefab=="leif_sparse") and h.targeting_buddy then
                for i=0,31 do
                    local angle=i*math.pi/16
                    for _,step in ipairs({12,8,5,3.25}) do
                        local px,pz=x+step*math.cos(angle),z+step*math.sin(angle)
                        local d=clearance(px,pz)
                        if d>score and not jammed(px,pz) and segment(a,px,pz,data.hazards,true) then
                            best,score={x=px,z=pz,id="shore:"..i..":"..step},d
                        end
                    end
                end
                if best then return best end
                -- Cornered at the water's edge: allow a tangential pass only
                -- around this pursuer. Keep every other hazard and path check.
                local others={}
                for _,v in ipairs(data.hazards) do
                    if v.guid~=h.guid or v.kind=="fire" then others[#others+1]=v end
                end
                local hx,hz=h.x-x,h.z-z
                local initial=hx*hx+hz*hz
                for i=0,31 do
                    local angle=i*math.pi/16
                    local ux,uz=math.cos(angle),math.sin(angle)
                    local ahead=math.max(0,ux*hx+uz*hz)
                    if initial-ahead*ahead>=initial*.64 then
                        for _,step in ipairs({12,8,5,3.25}) do
                            local px,pz=x+ux*step,z+uz*step
                            local d=clearance(px,pz)
                            if d>score and d>initial and not jammed(px,pz) and segment(a,px,pz,others,true) then
                                best,score={x=px,z=pz,id="shore_side:"..i..":"..step},d
                            end
                        end
                    end
                end
                return best
            end
        end
        local tested={}
        for _,h in ipairs(threats) do
            if h.prefab=="killerbee" or h.prefab=="frog" or spiders[h.prefab] or h.prefab=="spiderden" then
                -- Treat warriors and ordinary spiders as one pack. Dens, fire,
                -- unrelated enemies, water and blocked terrain remain hard constraints.
                local kind=(spiders[h.prefab] or h.prefab=="spiderden") and "spider" or h.prefab
                if not tested[kind] then
                    tested[kind]=true
                    local gap=swarm_gap(a,x,z,data.hazards,escape,kind,risks,jammed)
                    if gap then return gap end
                end
            end
        end
    end
    function P.arrived(a,x,z)
        local ax,az=E.position(a)
        return (ax-x)^2+(az-z)^2<=ARRIVAL_RADIUS^2
    end
    function P.point(a,args)
        if type(args.point_id)~="string" or not finite(args.x) or not finite(args.z) then return end
        local x,z=E.position(a);local entities=G.TheSim:FindEntities(x,0,z,20,nil,{"INLIMBO","FX","DECOR"})
        local data=P.observe(a,entities)
        if data then for _,p in ipairs(data.points) do
            if p.id==args.point_id and math.abs(p.x-args.x)<.01 and math.abs(p.z-args.z)<.01
                and segment(a,p.x,p.z,data.hazards) then return p end
        end end
    end
    return P
end
return M
