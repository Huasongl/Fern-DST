-- Forest generation only. Leave explicit player/world-preset choices intact.
local profile=GetModConfigData("buddy_food_world")
if profile=="carrot" or profile=="rich" then
    AddLevelPreInitAny(function(level)
        if level.location~="forest" or not level.overrides then return end
        local options=level.overrides
        local function raise(key)
            if options[key]==nil or options[key]=="default" then options[key]="often" end
        end
        raise("carrot")
        if profile=="rich" then
            raise("pigs")
            raise("ponds")
        end
    end)
end
