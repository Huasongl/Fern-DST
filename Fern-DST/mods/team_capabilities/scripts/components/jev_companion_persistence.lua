local Persistence=Class(function(self,inst)
    self.inst=inst
end)

function Persistence:OnSave()
    return self.server:save()
end

function Persistence:LoadPostPass(newents,data)
    -- World entities, including boats, are available by this stage.
    -- Repair a mistaken speaker label only in this local test world.
    local sid=(self.inst.meta and self.inst.meta.session_identifier) or (TheNet and TheNet.GetSessionIdentifier and TheNet:GetSessionIdentifier())
    if sid=="33841822D77BADC9" and type(data)=="table" and type(data.buddies)=="table" then
        local team={}
        for _,e in ipairs(data.buddies) do
            if type(e)=="table" and e.userid and e.id=="buddy1" and e.name=="肥鱼" then team[e.userid]=true end
        end
        for _,e in ipairs(data.buddies) do
            if type(e)=="table" and team[e.userid] and e.id=="buddy2" and e.name=="Cindy"
                and type(e.actor)=="table" and e.actor.prefab=="wickerbottom" then e.name="小克" end
        end
    end
    self.server:load(data,newents)
end

return Persistence
