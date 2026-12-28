-- Actor-local evidence only. No destination selection or task injection.
local M={}
function M.set_aside(a,e,now)
    if e and e.GUID then
        e._jev_set_aside={actor=a.GUID,expires=now+45}
    end
    return e
end
function M.resting(a,e,now)
    local mark=e._jev_set_aside
    return mark and mark.actor==a.GUID and now<mark.expires
end

-- Save the actual ignition site even if the subsequent retreat fails.
function M.lit(a,guid,x,z,now)
    a._jev_burn_sites=a._jev_burn_sites or {}
    a._jev_burn_sites[guid]={guid=guid,x=x,z=z,status="burning",seen=now}
end
function M.report(a,work,nearby,count,now,x,z)
    local sites=a._jev_burn_sites or {}
    local live,rows,ground={},{},{}
    for _,tree in ipairs(work.trees or {}) do
        if tree.status=="burnt" or tree.status=="burning" then
            sites[tree.guid]={guid=tree.guid,x=tree.x,z=tree.z,status=tree.status,seen=now}
            live[tree.guid]=true
        end
    end
    for _,r in ipairs(nearby) do
        if r.kind=="pickup" and r.product=="charcoal" then
            ground[#ground+1]={guid=r.guid,x=r.x,z=r.z,can_take=r.can_take}
        end
    end
    for id,t in pairs(sites) do
        -- Only clear a missing tree inside the actual 15-unit survey.
        -- Its disappearance is never evidence of a successful pickup.
        if not live[id] and (now<t.seen or now-t.seen>960 or (t.x-x)^2+(t.z-z)^2<=14^2) then
            sites[id]=nil
        else
            rows[#rows+1]={guid=id,x=t.x,z=t.z,status=t.status,visible=live[id]==true,seen=t.seen}
        end
    end
    table.sort(rows,function(l,r)
        if l.seen~=r.seen then return l.seen>r.seen end
        return l.guid<r.guid
    end)
    while #rows>24 do sites[table.remove(rows).guid]=nil end
    a._jev_burn_sites=sites
    if #rows>0 or #ground>0 or count>0 then
        return {sites=rows,ground=ground,carried=count}
    end
end
return M
