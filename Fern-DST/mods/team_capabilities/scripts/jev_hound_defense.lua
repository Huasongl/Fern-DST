-- Native, interruptible idle work and an optional escape leg. No new RPC.
local Route=require("jev_hound_route")
local Tools=require("jev_hound_tools")
local Save=require("jev_hound_save")
local Safety=require("jev_hound_safety")
local M={}
local function d2(x,z,u,v) return (x-u)^2+(z-v)^2 end

function M.install(G,E)
    local tools=Tools.new(G,E)
    local teams={}
    local function eligible(r)
        local a=r.buddy
        return r.portal_auto and not r.is_self and a~=r.player and (not a.userid or a.userid=="")
            and a._jev_companion_owner==r.player.userid and a._jev_companion_created_for==r.player.userid
            and (a._jev_companion_id=="buddy1" or a._jev_companion_id=="buddy2")
    end
    local function trace(event,a,details)
        if E.trace then details.buddy_guid=a.GUID; E.trace("hound_"..event,details) end
    end
    local function clear(a,x,z)
        local ax,az=E.position(a)
        local pf=G.TheWorld.Pathfinder
        return E.valid_point(a,x,z,50) and pf and pf:IsClear(ax,0,az,x,0,z,a.components.locomotor.pathcaps)
    end
    -- Track only traps whose actual deployment was observed, never adopt a player's.
    local function inspect(team,owner)
        local armed,spent,count={},nil,0
        for guid,ent in pairs(team.known) do
            local state=ent:IsValid() and ent._jev_teeth_owner==owner and tools.state(ent)
            if state then
                count=count+1
                local x,z=E.position(ent)
                if state=="armed" then
                    armed[#armed+1]={x=x,z=z,guid=guid}
                elseif state=="spent" then spent=ent end
            else team.known[guid]=nil end
        end
        return armed,spent,count
    end
    local function current(team,owner)
        if not team or not team.anchor:IsValid() or not team.keeper:IsValid() then return false end
        local book=team.keeper._jev_companion_places
        return team.keeper._jev_companion_owner==owner and book and book.home
            and book.home.anchor_id==team.home.anchor_id
            and E.place_target(team.keeper,book.home.anchor_id)==team.anchor
    end
    function E.hound_save(a,owner)
        local team=teams[owner]
        local book=a._jev_companion_places
        local home=book and book.home
        local anchor=home and E.place_target(a,home.anchor_id)
        if not anchor then return end
        if not team or team.anchor~=anchor or team.keeper~=a then
            team={anchor=anchor,home=home,keeper=a,known={}}
        end
        return Save.pack(team,owner,tools)
    end
    function E.hound_load(a,owner,data,newents)
        local restored=Save.unpack(data,owner,a,newents,tools)
        if restored then
            restored.unsafe_until=E.now()+6
            teams[owner]=restored
            trace("restored",a,{})
        end
    end
    function E.hound_field(r)
        if not eligible(r) then return end
        local team=teams[r.player.userid]
        if not current(team,r.player.userid) then return end
        local armed,_,count=inspect(team,r.player.userid)
        return {count=count,armed=#armed,limit=3}
    end
    local function protected_people(a,r,peer)
        local avoid={}
        local function add(p)
            if p and p~=a and p:IsValid() and not p:HasTag("playerghost") then
                local x,z=E.position(p)
                avoid[#avoid+1]={x=x,z=z}
            end
        end
        add(r.player);add(peer)
        for _,p in ipairs(G.AllPlayers or {}) do add(p) end
        return avoid
    end
    function E.hound_escape(r,threats,peer)
        if not eligible(r) then return end
        local team=teams[r.player.userid]
        if not current(team,r.player.userid) then return end
        if #threats>0 then team.unsafe_until=E.now()+6 end
        if not next(team.known) or E.health_ratio(r.buddy)<.35 or not G.TheWorld.state.isday then return end
        local a=r.buddy
        local x,z=E.position(a)
        local armed=inspect(team,r.player.userid)
        local people=protected_people(a,r,peer)
        local point=Route.choose({x=x,z=z},threats,armed,team.home,function(px,pz)
            for _,p in ipairs(people) do
                if d2(px,pz,p.x,p.z)<math.min(25,d2(x,z,p.x,p.z)) then return false end
            end
            return E.valid_point(a,px,pz,50)
        end)
        if point and clear(a,point.x,point.z) then return point end
    end
    local function safe_to_work(a)
        local c=a.components
        return G.TheWorld.state.isday and E.health_ratio(a)>.6
            and c.hunger and c.hunger:GetPercent()>.55 and c.sanity and c.sanity:GetPercent()>.4
            and not (c.temperature and (c.temperature:IsFreezing() or c.temperature:IsOverheating()))
            and not (a.IsAsleep and a:IsAsleep())
    end
    local function vacant(a,x,z)
        if not E.valid_point(a,x,z,50) then return false end
        for _,e in ipairs(G.TheSim:FindEntities(x,0,z,6,nil,{"INLIMBO","FX","DECOR"})) do
            if e~=a and (e:HasTag("structure") or e:HasTag("fire") or e:HasTag("player")
                or ((e:HasTag("hostile") or e:HasTag("monster")) and not (E.passive_shadow and E.passive_shadow(a,e)))
                or e:HasTag("farm_plant")
                or e.prefab=="trap_teeth_maxwell") then return false end
            if e.prefab=="trap_teeth" then
                local u,v=E.position(e)
                if e._jev_teeth_owner~=a._jev_companion_owner or d2(x,z,u,v)<2.2^2 then return false end
            end
        end
        return true
    end
    local function site(a,team)
        local home=team.home
        local ax,az=E.position(a)
        local start=team.angle or math.atan2(az-home.z,ax-home.x)
        for i=0,11 do
            local angle=start+i*math.pi/6
            local dx,dz=math.cos(angle),math.sin(angle)
            for _,dist in ipairs({37,39.8,42.6}) do
                local x,z=home.x+dx*dist,home.z+dz*dist
                if vacant(a,x,z) and clear(a,x,z) and E.valid_point(a,x+4*dx,z+4*dz,50) then
                    team.angle=angle
                    return {x=x,z=z}
                end
            end
        end
    end
    function E.hound_cancel(r,now)
        if r.hound_job then
            r.hound_job=nil
            r.hound_next=now+3
            E.stop(r.buddy)
        end
    end
    local function walk(r,job,now)
        local a=r.buddy
        local x,z=E.position(a)
        if d2(x,z,job.x,job.z)<=1.4^2 then return false end
        if not job.started then
            job.started=now
            r.hound_job=job
            E.move(a,job.x,job.z)
            trace("travel",a,{x=job.x,z=job.z})
        end
        return true
    end
    function E.hound_idle(r,now)
        local a=r.buddy
        if a._jev_companion_id~="buddy2" then return false end
        local job=r.hound_job
        if not eligible(r) or (job and now-job.started>13) then
            E.hound_cancel(r,now)
            return false
        end
        if now<(r.hound_next or 0) then return job~=nil end
        r.hound_next=now+(job and .25 or 3)
        local book=a._jev_companion_places
        local home=book and book.home
        local anchor=home and E.place_target(a,home.anchor_id)
        if not anchor or not safe_to_work(a) or (job and job.anchor~=anchor) then
            E.hound_cancel(r,now)
            return false
        end
        if a.sg:HasStateTag("busy") or a:GetBufferedAction() then return job~=nil end
        local owner=r.player.userid
        local team=teams[owner]
        if not team or team.anchor~=anchor then
            team={home=home,anchor=anchor,known={}}
            teams[owner]=team
        end
        team.keeper=a
        if now<(team.unsafe_until or 0) then
            E.hound_cancel(r,now)
            return false
        end
        if not job then
            local _,spent,count=inspect(team,owner)
            local x,z=E.position(a)
            -- A successful escape often ends beyond the construction ring.
            if spent and E.distance(a,spent)<=44 then
                local u,v=E.position(spent)
                if clear(a,u,v) then job={x=u,z=v,reset=spent,anchor=anchor} end
            end
            if not job then
                if count>=3 or d2(x,z,home.x,home.z)>46^2 then return false end
                local held=tools.held(a)
                if not held and (E.count(a,"houndstooth")<1 or E.count(a,"log")<3) then return false end
                job=site(a,team)
                if not job then return false end
                job.anchor=anchor
                if not held then
                    local rope=E.count(a,"rope")==0
                    if rope and E.count(a,"cutgrass")<9 then return false end
                    local ok,why
                    if rope then ok,why=tools.rope(a) else ok,why=tools.craft(a) end
                    trace("make",a,{recipe=rope and "rope" or "trap_teeth",accepted=ok,reason=why})
                    if not ok then r.hound_next=now+15 end
                    return ok
                end
            end
        end
        if not Safety.safe(G,E,a,job.x,job.z,now,team) then
            E.hound_cancel(r,now)
            return false
        end
        if walk(r,job,now) then return true end
        r.hound_job=nil
        r.hound_next=now+3
        E.stop(a)
        local revision=r.revision
        local function still_safe()
            return r.buddy==a and a:IsValid() and not E.dead(a) and r.player:IsValid()
                and not r.lease_expired and not r.active and not r.escape and eligible(r)
                and r.revision==revision and safe_to_work(a) and anchor:IsValid()
                and a._jev_companion_places and a._jev_companion_places.home==home
                and Safety.safe(G,E,a,job.x,job.z,E.now(),team)
        end
        if job.reset then
            local e=job.reset
            if not e:IsValid() or e._jev_teeth_owner~=owner or tools.state(e)~="spent" then return false end
            local ok,why=tools.reset(a,e,still_safe)
            trace("reset",a,{accepted=ok,guid=e.GUID,reason=why})
            return ok
        end
        if not vacant(a,job.x,job.z) then return false end
        local item=tools.held(a)
        if not item then return false end
        local ok,why=tools.deploy(a,job.x,job.z,still_safe,function(placed)
            if placed==item and placed._jev_teeth_owner==owner then
                team.known[placed.GUID]=placed
                trace("armed",a,{guid=placed.GUID})
            end
        end)
        trace("deploy",a,{accepted=ok,reason=why})
        return ok
    end
end
return M
