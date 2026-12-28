package.path="./mods/team_capabilities/scripts/?.lua;"..package.path
local Native=require("jev_companion_actions")
local Server=require("jev_companion_server")
local passed=0
local function test(name,fn) local ok,err=pcall(fn);assert(ok,name..": "..tostring(err));passed=passed+1;print("ok "..passed.." - "..name) end
local function fixture()
    local w={ents={},items={},time=0,known=true,proto=false,ingredients=true,land=true,deploy=true,builds=0,unlocks=0}
    function w:entity(id,prefab,x,z,tags)
        local e={GUID=id,prefab=prefab,x=x or 0,z=z or 0,valid=true,components={},tags=tags or {}}
        function e:IsValid() return self.valid end
        function e:HasTag(tag) return self.tags[tag] end
        e.Transform={GetWorldPosition=function() return e.x,0,e.z end}
        self.ents[id]=e;return e
    end
    local a=w:entity(1,"wilson",0,0,{player=true});w.actor=a;a.userid=nil
    a.components.inventory={FindItems=function(_,fn) local rows={};for _,i in ipairs(w.items) do if i:IsValid() and fn(i) then rows[#rows+1]=i end end;return rows end,
        GetEquippedItem=function() return w.equipped end,IsItemEquipped=function(_,i) return w.equipped==i end}
    a.components.locomotor={PushAction=function(_,q) w.action=q end}
    a.components.builder={ingredientmod=1,accessible_tech_trees={},accessible_tech_trees_no_temp={},
        KnowsRecipe=function() return w.known end,CanLearn=function() return true end,
        IsBuildBuffered=function() return false end,HasIngredients=function() return w.ingredients end,
        EvaluateTechTrees=function() w.evaluated=true end,
        MakeRecipe=function(_,recipe,point,rot,skin,done) w.builds=w.builds+1;w.pending={recipe=recipe,point=point,done=done};return true end,
        UnlockRecipe=function() w.unlocked=true;w.unlocks=w.unlocks+1 end,AddRecipe=function() end,
        ActivateCurrentResearchMachine=function() w.activated=true end,ConsumeTempTechBonuses=function() end}
    w.recipes={axe={name="axe",product="axe",ingredients={{type="flint",amount=1}},level={}},
        researchlab={name="researchlab",product="researchlab",placer="researchlab_placer",ingredients={{type="goldnugget",amount=1}},level={SCIENCE=1}},
        boards={name="boards",product="boards",ingredients={{type="log",amount=4}},level={SCIENCE=1}}}
    local G={Ents=w.ents,AllRecipes=w.recipes,EQUIPSLOTS={HANDS="hands"},ACTIONS={EQUIP="EQUIP",CHOP="CHOP",MINE="MINE"},
        GetValidRecipe=function(id) return w.recipes[id] end,CanPrototypeRecipe=function() return w.proto end,
        TheWorld={Map={CanDeployRecipeAtPoint=function() return w.deploy end}},
        Vector3=function(x,y,z) return {x=x,y=y,z=z} end,
        TheSim={FindEntities=function(_,x,y,z,r) local rows={};for _,e in pairs(w.ents) do if e.valid and (e.x-x)^2+(e.z-z)^2<=r*r then rows[#rows+1]=e end end;return rows end},
        BufferedAction=function(doer,target,action,item)
            local q={doer=doer,target=target,action=action,invobject=item}
            function q:AddSuccessAction(fn)
                local previous=self.success
                self.success=function() if previous then previous() end;fn() end
            end
            function q:AddFailAction(fn) self.fail=fn end
            return q
        end}
    w.env={position=function(e) return e.x,e.z end,distance=function(e,b) return math.sqrt((e.x-b.x)^2+(e.z-b.z)^2) end,
        count=function(_,prefab) local n=0;for _,i in ipairs(w.items) do if i:IsValid() and i.prefab==prefab then n=n+(i.count or 1) end end;return n end,
        valid_point=function(_,x,z,r) return w.land and x*x+z*z<=(r or 20)^2 end}
    w.G=G;w.native=Native.new(G,w.env)
    function w:tool(id,kind)
        local item=self:entity(id,kind=="CHOP" and "axe" or "pickaxe")
        item.components.equippable={equipslot="hands",IsRestricted=function() return false end,ShouldPreventUnequipping=function() return false end}
        item.components.tool={CanDoAction=function(_,work) return kind==work end}
        self.items[#self.items+1]=item;return item
    end
    function w:workable(id,prefab,kind)
        local e=self:entity(id,prefab,3,0);e.left=4
        e.components.workable={CanBeWorked=function() return true end,GetWorkAction=function() return kind end,GetWorkLeft=function() return e.left end}
        return e
    end
    return w
end

local function herd_scene()
    local w=fixture()
    local a=w.actor
    a.userid="host"
    w.G.AllPlayers={a}
    w.env.is_host_manager=function(actor) return actor==a end
    w.G.ACTIONS.USEITEMON="USEITEMON"
    w.G.ACTIONS.STOPUSINGITEM="STOPUSINGITEM"
    w.G.ACTIONS.ATTACK="ATTACK"
    w.G.TheWorld.state={isday=true}
    w.env.now=function() return w.time end
    function a:ClearBufferedAction() w.cleared=true end
    a.components.combat={CanTarget=function() return true end,SetTarget=function(c,t) c.target=t end}
    local b=w:entity(6,"beef_bell")
    w.items={b}
    b.components.useabletargeteditem={CanInteract=function() return not b.beef end}
    function b:GetBeefalo() return self.beef end
    function b:CleanUpBell() self.beef=nil end
    require("jev_beefalo_bell").attach(b)
    local e=w:entity(7,"beefalo",3,0,{beefalo=true})
    e.components.combat={}
    e.components.health={IsDead=function() return false end,maxhealth=1000,currenthealth=1000}
    e.components.rideable={GetRider=function() return nil end,IsSaddled=function() return e.saddled end}
    e.components.domesticatable={IsDomesticated=function() return e.domestic end,GetDomestication=function() return e.trained or 0 end}
    e.components.follower={GetLeader=function(c) return c.leader end}
    e.components.writeable={IsWritten=function(c) return e.named or c.text~=nil end,
        IsBeingWritten=function(c) return c.writer~=nil end,
        EndWriting=function(c)
            c.writer=nil
            if not c:IsWritten() then e.components.follower.leader=nil;b:CleanUpBell() end
        end,
        Write=function(c,actor,name)
            assert(c.writer==actor)
            if not w.reject_name then c.text=name end
            c:EndWriting()
        end}
    function e:GetIsInMood() return self.mood end
    function e:SetBeefBellOwner() self.components.follower.leader=b;b.beef=self;self.components.writeable.writer=a end
    function e:GetBeefBellOwner() return b.beef==self and a end
    w.other=w:entity(9,"beefalo",7,0,{beefalo=true})
    w.bind={op="beefalo_bell",args={target_guid=7,bell_action="bind"}}
    w.release={op="beefalo_bell",args={target_guid=7,bell_action="release"}}
    w.attack={op="attack",args={target_guid=7}}
    return w,a,b,e
end

test("bell links only a wild adult and a loaded hunting bell can be released",function()
    local w,a,b,e=herd_scene()
    local function row() return w.native.bell_scan(a,{e}).animals[1] end
    for _,flag in ipairs({"named","saddled","mood","domestic","trained"}) do
        e[flag]=1;assert(not row() and not w.native.start(a,w.bind,{}));e[flag]=nil
    end
    e.tags.baby=true;assert(not row());e.tags.baby=nil
    e.components.follower.leader=w.other
    assert(not w.native.start(a,w.bind,{}))
    e.components.follower.leader=nil
    assert(row().can_bind and not row().isolated and not row().can_attack)
    assert(w.native.start(a,w.bind,{}) and w.action.action=="USEITEMON" and w.action.invobject==b)
    e.mood=true;assert(not w.action.validfn());e.mood=false
    e:SetBeefBellOwner()
    w.action.success()
    assert(not e.components.writeable.writer and e.components.writeable.text=="小远")
    local s,r,d=w.native.progress(a,w.bind,{})
    assert(s=="completed" and r=="beefalo_bound" and d.target_guid==7)
    assert(not w.native.start(a,w.attack,{}))
    local saved={}
    b:OnSave(saved)
    b._jev_lure_owner=nil;b._jev_lure_target=nil
    assert(not w.native.start(a,w.release,{}))
    b:OnLoad(saved)
    a.x=60
    assert(not row() and not w.native.start(a,w.release,{}))
    e.x=58
    assert(row().isolated and row().can_release and not row().can_attack)
    assert(w.native.start(a,w.release,{}) and w.action.action=="STOPUSINGITEM" and w.action.validfn())
    e.components.follower.leader=nil;e.components.writeable.text=nil;b:CleanUpBell();w.action.success()
    assert(select(2,w.native.progress(a,w.release,{}))=="beefalo_released")
    assert(row().can_attack and not b._jev_lure_owner)
end)

test("bell cancellation must not acknowledge a vanished link or take a tethered animal",function()
    local w,a,b,e=herd_scene()
    e.tags.hitched=true;assert(not w.native.start(a,w.bind,{}));e.tags.hitched=nil
    w.reject_name=true
    assert(w.native.start(a,w.bind,{}))
    e:SetBeefBellOwner()
    w.action.success()
    assert(not b:GetBeefalo() and not b._jev_lure_owner)
    assert(w.native.progress(a,w.bind,{})=="failed")
end)

test("beefalo isolation is centered on the animal and rechecked mid-combat",function()
    local w,a,b,e=herd_scene()
    e.x=12;w.other.x=50
    assert(not w.native.start(a,w.attack,{}))
    w.other.x=56
    w.G.TheWorld.state.isspring=true
    assert(not w.native.start(a,w.attack,{}))
    w.G.TheWorld.state.isspring=false
    assert(w.native.start(a,w.attack,{}) and w.action.validfn())
    w.other.x=42
    assert(not w.action.validfn())
    local s,r=w.native.progress(a,w.attack,{})
    assert(s=="interrupted" and r=="beefalo_not_isolated_or_protected" and w.cleared)
    assert(not a.components.combat.target)
    e:SetBeefBellOwner()
    assert(w.native.bell_scan(a,{e}).other_bond and not w.native.start(a,w.release,{}))
end)

local function pot_scene()
    local w=fixture()
    local a=w.actor
    local pot=w:entity(5,"cookpot",1,0)
    function pot:ListenForEvent(event,fn) self[event]=fn end
    function pot:RemoveEventCallback(event,fn) self[event]=nil end
    function pot:DoTaskInTime(_,fn) w.timer={run=fn,Cancel=function(t) t.cancelled=true end};return w.timer end
    w.env.place_target=function() return pot end
    local c={slots={},opens=0}
    local s={}
    pot.components.container=c;pot.components.stewer=s
    function c:IsOpenedByOthers() return self.occupied end
    function c:IsOpenedBy(actor) return self.actor==actor end
    function c:CanOpen() return not self.locked end
    function c:Open(actor) self.opens=self.opens+1;if not self.denied then self.actor=actor end end
    function c:Close(actor) self.actor=nil;if pot.onclose then pot:onclose({doer=actor}) end end
    function c:CanTakeItemInSlot() return true end
    function c:GiveItem(item,slot) assert(self.actor==a);self.slots[slot]=item;return true end
    function s:IsDone() return false end
    function s:IsCooking() return self.cooking end
    function s:CanCook() return #c.slots==4 end
    function s:StartCooking(actor) assert(c.actor==actor);self.cooking=true;c:Close(actor) end
    for id=11,14 do w.items[#w.items+1]=w:entity(id,"berries") end
    function a.components.inventory:RemoveItem(item) return table.remove(w.items,1) end
    function w:load() return self.native.start(a,{op="cook_load",args={building_id="building:5",prefab="berries"}},{}) end
    function w:cook() return self.native.start(a,{op="start_meal",args={building_id="building:5"}},{}) end
    return w,c,s
end

test("one native lid open for four ingredients and native close on cooking",function()
    local w,c,s=pot_scene()
    for i=1,4 do assert(w:load() and c.opens==1 and #c.slots==i) end
    assert(w:cook() and c.opens==1 and s.cooking and not c.actor and w.timer.cancelled)
end)

test("busy or unopened pot consumes nothing and an interrupted load closes only its own lid",function()
    local w,c=pot_scene()
    for _,flag in ipairs({"occupied","denied","locked"}) do
        c[flag]=true;assert(not w:load() and #w.items==4);c[flag]=nil
    end
    assert(w:load())
    w.timer.run()
    assert(not c.actor and #c.slots==1)
    c:Open(w.actor)
    w.timer=nil
    for i=1,3 do assert(w:load()) end
    assert(not w.timer)
    c.occupied=true;assert(not w:cook())
    c.occupied=nil;assert(w:cook())
end)

test("food telemetry preserves negative effects and native eating counts successful bites only",function()
    local w=fixture()
    local a=w.actor
    local item=w:entity(10,"monstermeat")
    item.components.edible={healthvalue=-20,sanityvalue=-15,GetHealth=function() return -20 end,
        GetHunger=function() return 18.75 end,GetSanity=function() return -15 end}
    a.components.health={};a.components.hunger={};a.components.sanity={}
    a.components.eater={CanEat=function() return true end,PrefersToEat=function(_,food) return food==item end,
        DoFoodEffects=function() return true end,healthabsorption=1,hungerabsorption=1,sanityabsorption=1}
    w.items={item};w.G.ACTIONS.EAT="EAT"
    local foods=w.native.foods(a)
    assert(#foods==1 and foods[1].health_delta==-20 and foods[1].sanity_delta==-15 and foods[1].hunger_delta==18.75)
    local r={}
    local args={prefab="monstermeat",total_count=1,task_key="meal"}
    local failed={op="eat",args=args}
    assert(w.native.start(a,failed,r) and w.action.invobject==item and w.action.validfn())
    w.items={}
    assert(not w.action.validfn())
    w.action.fail()
    assert(w.native.progress(a,failed,r)=="failed" and failed.receipt.count==0 and r.transfer_totals.meal==nil)
    w.items={item}
    local q={op="eat",args=args}
    assert(w.native.start(a,q,r))
    w.action.success()
    local status,reason,data=w.native.progress(a,q,r)
    assert(status=="completed" and reason=="food_eaten" and data.count==1)
    local previous=w.action
    local retry={op="eat",args=args}
    assert(w.native.start(a,retry,r) and w.action==previous)
    assert(w.native.progress(a,retry,r)=="completed")
end)

test("work targets expose actual drops and exclude buildings, burning or distant entities",function()
    local w=fixture();local tree=w:workable(2,"evergreen","CHOP");local rock=w:workable(3,"rock2","MINE")
    assert(w.native.work_target(w.actor,tree.GUID).products[1]=="log")
    assert(w.native.work_target(w.actor,rock.GUID).products[3]=="goldnugget")
    rock.prefab="wall_stone";assert(not w.native.work_target(w.actor,rock.GUID))
    tree.components.burnable={IsBurning=function() return true end};assert(not w.native.work_target(w.actor,tree.GUID))
    tree.components.burnable=nil;tree.x=30;assert(not w.native.work_target(w.actor,tree.GUID))
end)

test("pig house salvage is isolated, rechecked and requires explicit solo host intent",function()
    local w=fixture();local a=w.actor
    local h=w:workable(2,"pighouse","HAMMER")
    w.G.AllPlayers={a};w.G.ACTIONS.HAMMER="HAMMER";w.G.TheWorld.state={isday=true}
    w.env.is_host_manager=function() return true end
    a._jev_companion_slot={host_manager=true}
    a._jev_companion_places={home={x=0,z=0}}
    assert(not w.native.work_target(a,2))
    a._jev_companion_places.home.x=70
    h._jev_player_house=true;assert(not w.native.work_target(a,2));h._jev_player_house=nil
    local pig=w:entity(3,"pigman",4,0)
    assert(not w.native.work_target(a,2));pig.valid=false
    assert(w.native.work_target(a,2).work=="HAMMER")
    local r={is_self=true,host_return=true,buddy=a,player=a}
    local q={op="work",args={target_guid=2,work="HAMMER"}}
    w.equipped=w:tool(4,"HAMMER")
    assert(not w.native.start(a,q,r))
    q.args.salvage_house=true
    w.G.AllPlayers[2]={};assert(not w.native.start(a,q,r));w.G.AllPlayers[2]=nil
    assert(w.native.start(a,q,r) and w.action.target==h)
    h.left=0;w.action.success()
    local status,reason=w.native.progress(a,q,r)
    assert(status=="completed" and reason=="work_finished")
end)

local function stow_fixture()
    local w=fixture();local tool=w:tool(120000,"CHOP");w.equipped=tool
    tool.components.inventoryitem={cangoincontainer=true}
    local inv=w.actor.components.inventory;inv.itemslots={};inv.maxslots=1
    inv.GetOverflowContainer=function() return nil end
    inv.CanTakeItemInSlot=function() return true end
    inv.Unequip=function() w.equipped=nil;return tool end
    inv.GiveItem=function(_,item,slot) inv.itemslots[slot]=item;return true end
    inv.Equip=function(_,item) w.equipped=item end
    return w,tool
end
test("unequip stows the real equipped tool and reports observed native progress",function()
    local w,tool=stow_fixture()
    local q={op="unequip",args={item_guid=tool.GUID}}
    assert(w.native.start(w.actor,q))
    assert(not w.equipped and w.actor.components.inventory.itemslots[1]==tool)
    local status,reason=w.native.progress(w.actor,q);assert(status=="completed" and reason=="unequipped")
end)
test("unequip rejects full inventory, restricted gear and unowned items without stripping equipment",function()
    local w,tool=stow_fixture();w.actor.components.inventory.itemslots[1]=w:entity(7,"rocks")
    local q={op="unequip",args={item_guid=tool.GUID}}
    local ok,reason=w.native.start(w.actor,q);assert(not ok and reason=="inventory_full_or_rejected" and w.equipped==tool)
    w.actor.components.inventory.itemslots={}
    tool.components.equippable.ShouldPreventUnequipping=function() return true end
    assert(not w.native.start(w.actor,q) and w.equipped==tool)
    assert(not w.native.start(w.actor,{op="unequip",args={item_guid=999999}}) and w.equipped==tool)
end)
test("unequip waits out a busy craft animation and rechecks storage before changing equipment",function()
    local w,tool=stow_fixture();local busy=true
    w.actor.sg={HasStateTag=function() return busy end}
    local q={op="unequip",args={item_guid=tool.GUID}}
    assert(w.native.start(w.actor,q) and q.deferred and w.equipped==tool)
    w.actor.components.inventory.itemslots[1]=w:entity(7,"rocks");busy=false
    local status,reason=w.native.progress(w.actor,q)
    assert(status=="failed" and reason=="inventory_full_or_rejected" and w.equipped==tool)
end)

test("equip uses only the companion inventory and confirms actual equipped state",function()
    local w=fixture();local tool=w:tool(2,"CHOP");w:entity(3,"axe")
    assert(not w.native.start(w.actor,{op="equip",args={item_guid=3}}))
    local q={op="equip",args={item_guid=tool.GUID}};assert(w.native.start(w.actor,q))
    assert(not w.native.progress(w.actor,q))
    w.equipped=tool;assert(w.native.progress(w.actor,q)=="completed")
end)

test("work requires the matching equipped tool and a real decrease in work",function()
    local w=fixture();local tree=w:workable(2,"evergreen","CHOP");w:tool(3,"MINE")
    local q={op="work",args={target_guid=2,work="CHOP"}}
    assert(not w.native.start(w.actor,q));w.equipped=w:tool(4,"CHOP")
    assert(w.native.start(w.actor,q));assert(not w.native.progress(w.actor,q))
    tree.left=3;assert(w.native.progress(w.actor,q)=="completed")
    assert(w.native.start(w.actor,q));w.action.success()
    assert(w.native.progress(w.actor,q)=="failed")
end)

test("real-world tree, mining and equipment IDs are independent of coordinate limits",function()
    local w=fixture();local tree=w:workable(109348,"evergreen","CHOP")
    local axe=w:tool(119922,"CHOP")
    local equip={op="equip",args={item_guid=axe.GUID}}
    assert(w.native.start(w.actor,equip))
    w.equipped=axe;assert(w.native.progress(w.actor,equip)=="completed")
    local q={op="work",args={target_guid=tree.GUID,work="CHOP"}}
    assert(w.native.start(w.actor,q));tree.left=tree.left-1
    assert(w.native.progress(w.actor,q)=="completed")
    local rock=w:workable(200000001,"rock2","MINE");w.equipped=w:tool(200000002,"MINE")
    q={op="work",args={target_guid=rock.GUID,work="MINE"}}
    assert(w.native.start(w.actor,q));rock.left=rock.left-1
    assert(w.native.progress(w.actor,q)=="completed")
    -- Even an existing table entry must not make a malformed ID acceptable.
    for _,id in ipairs({0,-1,1.5,math.huge,"109348",9007199254740992}) do
        w.ents[id]=tree
        assert(not w.native.start(w.actor,{op="work",args={target_guid=id,work="CHOP"}}))
    end
end)

test("combat distinguishes own hits, sister hits and a lost target",function()
    local w=fixture()
    local a=w.actor
    w.env.now=function() return 1 end
    local e=w:entity(56,"spider")
    local pet={}
    a.components.combat={CanTarget=function() return true end,SetTarget=function() end}
    a.components.ghostlybond={summoned=true,ghost=pet}
    e.components.health={IsDead=function() return false end,currenthealth=100}
    e.components.combat={}
    local events={}
    e.ListenForEvent=function(_,k,fn) events[k]=fn end
    e.RemoveEventCallback=function(_,k,fn) assert(events[k]==fn);events[k]=nil end
    local q={op="attack",args={target_guid=56}}
    assert(w.native.start(a,q,{}))
    for _,attacker in ipairs({a,pet,{}}) do events.attacked(e,{attacker=attacker,damage=10}) end
    events.attacked(e,{attacker=pet,damage=20,damageresolved=0})
    assert(q.actor_hits==1 and q.sister_hits==1)
    q.close_combat()
    assert(not next(events))
    e.valid=false
    assert(w.native.progress(a,q)=="interrupted")
    q.target_died=true
    assert(select(2,w.native.progress(a,q))=="target_killed")
end)

test("ice layer, unchanged work, and empty glacier are distinct",function()
    local w=fixture();local ice=w:workable(2,"rock_ice","MINE");w.equipped=w:tool(3,"MINE")
    local function mine(stage)
        local q={op="work",args={target_guid=2,work="MINE"}}
        ice.stage="medium";ice.left=1
        assert(w.native.start(w.actor,q));ice.stage=stage;ice.left=4
        w.action.success()
        return select(2,w.native.progress(w.actor,q))
    end
    assert(mine("short")=="work_progressed")
    assert(mine("medium")=="work_did_not_progress")
    assert(mine("empty")=="work_finished")
end)

test("final chop keeps the original counter when DST replaces the tree with a diggable stump",function()
    local w=fixture();local tree=w:workable(2,"evergreen","CHOP");w.equipped=w:tool(3,"CHOP")
    tree.left=1
    local q={op="work",args={target_guid=2,work="CHOP"}};assert(w.native.start(w.actor,q))
    local original=tree.components.workable;local remaining=1
    original.GetWorkLeft=function() return remaining end
    remaining=0;tree.tags.stump=true
    tree.components.workable={GetWorkLeft=function() return 1 end,GetWorkAction=function() return "DIG" end}
    w.action.success()
    local status,reason=w.native.progress(w.actor,q)
    assert(status=="completed" and reason=="work_finished")
end)

test("a replacement work component cannot fabricate progress in the original action",function()
    local w=fixture();local tree=w:workable(2,"evergreen","CHOP");w.equipped=w:tool(3,"CHOP")
    local q={op="work",args={target_guid=2,work="CHOP"}};assert(w.native.start(w.actor,q))
    tree.components.workable={GetWorkLeft=function() return 1 end}
    assert(not w.native.progress(w.actor,q))
    w.action.success();assert(w.native.progress(w.actor,q)=="failed")
end)

test("target removal alone is not proof that the companion finished working",function()
    local w=fixture();local tree=w:workable(2,"evergreen","CHOP");w.equipped=w:tool(3,"CHOP")
    local q={op="work",args={target_guid=2,work="CHOP"}};assert(w.native.start(w.actor,q))
    tree.valid=false;assert(not w.native.progress(w.actor,q))
    w.action.success();assert(w.native.progress(w.actor,q)=="completed")
end)

test("recipe facts and native crafting respect current materials and technology",function()
    local w=fixture();w.known=false
    local row=w.native.recipe(w.actor,"boards");assert(not row.ready and row.reason=="technology_or_unlock_required")
    assert(not w.native.start(w.actor,{op="craft",args={recipe_id="boards"}}))
    w.proto=true;w.ingredients=false;assert(w.native.recipe(w.actor,"boards").reason=="ingredients_missing")
    w.ingredients=true;local q={op="craft",args={recipe_id="boards"}}
    assert(w.native.start(w.actor,q) and w.builds==1 and not w.unlocked)
    w.pending.done();assert(w.unlocked and w.activated and not w.native.progress(w.actor,q))
    w.items[#w.items+1]=w:entity(9,"boards");assert(w.native.progress(w.actor,q)=="completed")
end)

test("special or dynamic recipes are reported unsupported and cannot be executed",function()
    local w=fixture();w.recipes.special={name="special",product="x",character_ingredients={{}},ingredients={},level={}}
    assert(not w.native.recipe(w.actor,"special").supported)
    assert(not w.native.start(w.actor,{op="craft",args={recipe_id="special"}}))
    w.recipes.dynamic={name="dynamic",product=function() end,numtogive=function() end,ingredients={},level={}}
    assert(not w.native.recipe(w.actor,"dynamic").supported)
end)

test("placement checks land and actual new output before completing",function()
    local w=fixture();local old=w:entity(9,"researchlab",2,0,{structure=true})
    local q={op="place",args={recipe_id="researchlab",x=0,z=0,radius=6}}
    w.land=false;assert(not w.native.start(w.actor,q) and w.builds==0)
    w.land=true;w.deploy=false;assert(not w.native.start(w.actor,q) and w.builds==0)
    w.deploy=true;assert(w.native.start(w.actor,q));w.pending.done()
    assert(not w.native.progress(w.actor,q))
    local point=w.pending.point;w:entity(10,"researchlab",point.x,point.z,{structure=true})
    assert(w.native.progress(w.actor,q)=="completed")
    assert(w.actor._jev_companion_last_build==10 and old.valid)
end)

test("recipe search is paginated and expands only the bounded watched set",function()
    local w=fixture()
    for i=1,80 do local id="custom_"..i;w.recipes[id]={name=id,product=id,ingredients={},level={}} end
    local result=w.native.query(w.actor,{query="custom_",limit=24});assert(result.total==80 and #result.recipes==24 and result.next_offset==24)
    w.native.query(w.actor,{query="custom_",offset=24,limit=24});w.native.query(w.actor,{query="custom_",offset=48,limit=24})
    assert(#w.actor._jev_companion_recipes==48)
    assert(not w.native.query(w.actor,{limit=1000}))
end)

test("server native dispatch is versioned, deduplicated and interrupted by a newer intent",function()
    local w=fixture();local owner=w:entity(10,"wilson");owner.userid="A"
    local replies={};local env=w.env
    env.now=function() return w.time end;env.find_buddy=function() return w.actor end
    env.dead=function() return false end;env.stop=function() w.stops=(w.stops or 0)+1 end
    env.snapshot=function() return {} end;env.reply=function(_,p) replies[#replies+1]=p end
    env.begin=w.native.start;env.progress=w.native.progress;env.query=w.native.query
    local server=Server.new(env)
    server:request(owner,{id="c:1",seq=1,op="bind"});local token=replies[#replies].token
    local q={id="c:2",seq=2,token=token,revision=0,op="craft",args={recipe_id="axe"}}
    server:request(owner,q);server:request(owner,q);assert(w.builds==1)
    server:request(owner,{id="c:3",seq=3,token=token,revision=1,op="intent"})
    assert(not server.owners.A.active and w.stops>=1)
    w.pending.done();w.items[#w.items+1]=w:entity(11,"axe");server:tick()
    assert(q.last.status=="interrupted")
end)

test("camp snapshot reports sewing kit costs before any recipe query",function()
    local w=fixture()
    w.recipes.sewing_kit={name="sewing_kit",product="sewing_kit",
        ingredients={{type="silk",amount=8},{type="log",amount=1},{type="houndstooth",amount=2}},level={SCIENCE=2}}
    w.ingredients=false
    local row=w.native.snapshot(w.actor,{}).recipes.sewing_kit
    assert(row and not row.ready and row.product=="sewing_kit")
    assert(row.ingredients[1].prefab=="silk" and row.ingredients[1].missing==8)
    assert(row.ingredients[3].prefab=="houndstooth" and row.ingredients[3].missing==2)
end)

test("recipe wire budgets preserve pagination and bound the snapshot catalogue",function()
    local w=fixture();w.env.encoded_size=function() return 8000 end
    local result=w.native.query(w.actor,{limit=24})
    assert(#result.recipes==2 and result.next_offset==2 and result.total==3)
    local state=w.native.snapshot(w.actor,{})
    local count=0;for _ in pairs(state.recipes) do count=count+1 end
    assert(count<=3)
end)

test("chained crafting waits out busy animations and rechecks materials before starting",function()
    local w=fixture();local busy=true
    w.actor.sg={HasStateTag=function() return busy end}
    local q={op="craft",args={recipe_id="axe"}}
    assert(w.native.start(w.actor,q) and q.deferred and w.builds==0)
    assert(not w.native.progress(w.actor,q) and w.builds==0)
    busy=false;w.ingredients=false
    assert(w.native.progress(w.actor,q)=="failed" and w.builds==0)
    w.ingredients=true;assert(w.native.start(w.actor,q) and w.builds==1)
end)

print("1.."..passed)
