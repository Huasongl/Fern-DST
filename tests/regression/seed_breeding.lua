-- Native actions must still match a live, re-observed plot option.
local function yes() return true end
local function no() return false end
local function noop() end
local function entity(id,p)
    return {GUID=id,prefab=p,IsValid=yes,HasTag=no,components={},x=0,z=0,
        Transform={GetWorldPosition=function() return 0,0,0 end}}
end
local now=0
local G={TheWorld={state={isday=true},components={}},TheSim={},Ents={},EQUIPSLOTS={HANDS="hands"},
    ACTIONS={GIVE="give",DROP="drop",STORE="store",BAIT="bait",CHECKTRAP="check",PICKUP="pickup",
        DIG="dig",TILL="till",DEPLOY="deploy"},WORLD_TILES={FARMING_SOIL=5},
    GetTime=function() return now end,
    BufferedAction=function(a,e,act,v,pt) return {target=e,action=act,item=v,pt=pt} end,
    Vector3=function(x,y,z) return {x=x,z=z} end}
local E={dead=no,valid_point=yes,now=G.GetTime,position=function(e) return e.x,e.z end,
         distance=function(a,b) return math.sqrt((a.x-b.x)^2+(a.z-b.z)^2) end}
local a=entity(1,"wickerbottom")
local bag,objects={},{}
local inv={GetEquippedItem=function() return bag.farm_hoe end,
    FindItems=function(_,fn)
        local out={}
        for _,v in pairs(bag) do if fn(v) then table.insert(out,v) end end
        return out
    end}
a.components.inventory=inv
function E.count(_,p) return bag[p] and bag[p].n or 0 end
function G.TheSim:FindEntities(x,y,z,r,tags)
    local out={}
    for _,e in ipairs(objects) do
        if (not tags or e:HasTag(tags[1])) and (x-e.x)^2+(z-e.z)^2<=r*r then table.insert(out,e) end
    end
    return out
end
local function own(p,n,components)
    local v=entity(10,p)
    v.n=n
    v.components=components or {}
    bag[p]=v
    return v
end
local function push(_,job,act) job.action=act.action;job.native_succeeded=true;return true end
local B=require("jev_seed_breeding")
local cage=entity(18,"birdcage")
local bird
cage.components.occupiable={GetOccupant=function() return bird end,CanOccupy=yes}
cage.components.trader={WantsToAccept=yes}
G.Ents[18]=cage
objects={cage}
local function action(expected)
    local f={options={},near_home=true,plants=0}
    B.scan(G,E,a,a,f,yes)
    local opt=f.options[1]
    if not expected then assert(not opt);return end
    local q={op=opt.action,args=opt}
    assert(B.start(G,E,push,a,q) and q.action==expected)
end
own("birdtrap",1)
action("drop")
local trap=entity(19,"birdtrap")
G.Ents[19]=trap
objects={cage,trap}
trap.components.trap={IsSprung=no,AcceptingBait=yes,IsBaited=no}
own("seeds",1)
action(nil)
bag.seeds.n=2
action("bait")
trap.components.trap.IsSprung=yes
action("check")
bird=nil
local crow=own("crow",1,{occupier={}})
action("store")
bird=crow
action(nil)
own("tomato",1)
action("give")
local seed=entity(20,"tomato_seeds")
G.Ents[20]=seed
seed.components.inventoryitem={}
objects={cage,seed}
action("pickup")
local report={options={},near_home=true,plants=0}
B.scan(G,E,a,a,report,yes)
assert(report.cage=="occupied" and report.bird_drops.tomato_seeds and #report.options==1)
local pickup={op="farm_birdloot",args=report.options[1]}
assert(B.start(G,E,push,a,pickup))
assert(B.progress(E,a,pickup)=="failed")
own("tomato_seeds",1)
assert(B.progress(E,a,pickup)=="completed")
bag.tomato_seeds=nil
bag.tomato=nil
for _,crop in ipairs({"asparagus","garlic","pumpkin","onion"}) do
    own(crop,1)
    local view={options={},near_home=true,plants=0}
    objects={cage}
    B.scan(G,E,a,a,view,yes)
    assert(view.options[1].action=="farm_bird"..crop)
    local give={op=view.options[1].action,args=view.options[1]}
    assert(B.start(G,E,push,a,give))
    assert(B.progress(E,a,give)=="failed")
    bag[crop]=nil
    assert(B.progress(E,a,give)=="completed")
end
local store={op="farm_birdstore",subject=cage,args={}}
assert(B.progress(E,a,store)=="completed")
bird=nil
assert(B.progress(E,a,store)=="failed")
G.TheWorld.state.isday=false
objects={cage,trap}
local night={options={},near_home=true,plants=0}
B.scan(G,E,a,a,night,yes)
assert(night.cage=="empty" and night.trap_state=="sprung" and #night.options==0)
G.TheWorld.state.isday=true
local plants={}
objects=plants
for i=1,2 do
    local p=entity(i+20,"farm_plant_randomseed")
    p.plant_def={is_randomseed=true}
    function p:HasTag(t) return t=="farm_plant" end
    plants[i]=p
end
assert(B.trials(G,E,a))
plants[2].plant_def={product="tomato"}
assert(not B.trials(G,E,a))

G.Ents[100]=entity(100,"researchlab")
a._jev_companion_slot={id="buddy2"}
a._jev_companion_places={home={anchor_id="lab",x=0,z=0},rows={lab={guid=100}}}
G.TheWorld.Map={GetTileCenterPoint=function() return 0,0,0 end,
    GetTileAtPoint=function(_,x,_,z) return math.abs(x)<2 and math.abs(z)<2 and 5 or 0 end,
    GetTileCoordsAtPoint=function() return 1,1 end}
local occupied={}
function G.TheWorld.Map:CanTillSoilAtPoint(x,_,z)
    for _,p in ipairs(occupied) do if (x-p.x)^2+(z-p.z)^2<1.25^2 then return false end end
    return true
end
bag={}
own("seeds",9,{farmplantable={}})
own("farm_hoe",1,{farmtiller={}})
objects={}
local farm=require("jev_home_farm").new(G,E,push)
do
    local box=entity(985,"treasurechest")
    box.components.container={}
    G.Ents[985]=box
    a.userid,a._jev_companion_owner="alice","alice"
    local slot=a._jev_companion_slot
    slot.host_manager,slot.solo_host,slot.camp_manager=true,yes,yes
    E.is_host_manager=yes
    farm.mark_bin(a,box,true)
    assert(farm.scan(a).solo_keeper)
    slot.solo_host=no
    assert(not farm.scan(a).solo_keeper)
    G.Ents[985]=nil
    a.userid,a._jev_companion_owner=nil,nil
    slot.host_manager,slot.solo_host,slot.camp_manager=nil,nil,nil
end
for i=1,8 do
    local r=farm.scan(a)
    local opt=r.options[1]
    assert(opt and opt.action=="farm_till" and (opt.x~=0 or opt.z~=0))
    local q={args={plot_id=opt.id}}
    assert(farm.run(a,q) and q.job.action=="till")
    occupied[i]=opt
end
local junk=entity(101,"farm_soil_debris")
junk.components.workable={GetWorkAction=function() return "dig" end,CanBeWorked=yes}
function junk:HasTag(tag) return tag=="farm_debris" end
-- Same edge plot as the solo world. Tile centre is in camp, far corner is not.
do
    local saved, map, old = a._jev_companion_places.home, G.TheWorld.Map, occupied
    a._jev_companion_places.home={anchor_id="lab",x=-82,z=-42}
    a.x,a.z=-89,-38
    local function center(v) return math.floor(v/4)*4+2 end
    G.TheWorld.Map={
        GetTileCenterPoint=function(_,x,_,z) return center(x),0,center(z) end,
        GetTileCoordsAtPoint=function(_,x,_,z) return center(x),center(z) end,
        GetTileAtPoint=function(_,x,_,z)
            return (center(x)==-90 or center(x)==-94) and center(z)==-38 and 5 or 0
        end,
        CanTillSoilAtPoint=map.CanTillSoilAtPoint,
    }
    occupied={}
    for i=1,9 do
        local r=farm.scan(a)
        assert(r.fields==1)
        local pt=r.options[1]
        assert(pt and pt.action=="farm_till" and center(pt.x)==-90 and center(pt.z)==-38)
        local dx,dz=math.abs(pt.x+90),math.abs(pt.z+38)
        assert((dx==0 or math.abs(dx-1.3)<.001) and (dz==0 or math.abs(dz-1.3)<.001))
        occupied[i]=pt
    end
    assert(#farm.scan(a).options==0)
    junk.x,junk.z=-91.9,-36.1
    objects={junk}
    assert(farm.scan(a).need_shovel)
    local full=farm.scan(a)
    assert(full.verified.last_plots[1].clear_cells[1]==7)
    assert(full.field_view=="full" and full.verified.last_plots[1].cells[1]:find("farm_soil_debris"))
    a.x=-83
    assert(farm.scan(a).field_view=="partial")
    a.x=-77
    local away=farm.scan(a)
    assert(away.near_home and away.field_view=="unseen" and #away.verified.last_plots[1].cells==1)
    a.x=-89
    junk.x=-92.1
    assert(not farm.scan(a).need_shovel)
    a.x,a.z,junk.x,junk.z=0,0,0,0
    a._jev_companion_places.home,G.TheWorld.Map,occupied=saved,map,old
end
objects={junk}
assert(farm.scan(a).need_shovel)
local nutrients={20,20,20}
G.TheWorld.components.farming_manager={GetTileNutrients=function() return unpack(nutrients) end,IsSoilMoistAtPoint=yes}
-- A newly ploughed tile must pass cleanup and nine distinct verified cells.
do
    local Grid=require("jev_farm_grid")
    local oldhand,oldaction=inv.GetEquippedItem,G.ActionHandler
    local dig=entity(1300,"shovel")
    local spent=0
    dig.components.tool={CanDoAction=function(_,act) return act==G.ACTIONS.DIG end}
    dig.components.finiteuses={GetUses=function() return 10-spent end,
        OnUsedAsItem=function(_,act) assert(act==G.ACTIONS.DIG);spent=spent+1 end}
    local hand=dig
    inv.GetEquippedItem=function() return hand end
    G.TheWorld.ismastersim=true
    G.ActionHandler=function(act,state) assert(state=="dig_start");return act end
    Grid.install(G,function(id,_,fn) G.ACTIONS[id]={fn=fn};return G.ACTIONS[id] end,
        function(sg) assert(sg=="wilson") end)
    local function soil(id,x,z)
        local e=entity(id,"farm_soil")
        e.x,e.z=x,z
        function e:HasTag(tag) return tag=="soil" and not self.gone end
        function e:PushEvent(name) assert(name=="collapsesoil");self.gone=true end
        G.Ents[id]=e
        table.insert(objects,e)
        return e
    end
    local function opt(r,op)
        for _,v in ipairs(r.options) do if v.action==op then return v end end
    end
    occupied={}
    objects={junk}
    local off=soil(1301,-.77,1.18)
    local middle=soil(1302,0,0)
    local r=farm.scan(a)
    assert(r.grid[1].phase=="clear_debris" and opt(r,"farm_weed") and not opt(r,"farm_sow"))
    table.remove(objects,1)
    hand=bag.farm_hoe
    r=farm.scan(a)
    assert(r.need_shovel and not opt(r,"farm_till") and not opt(r,"farm_sow"))
    hand=dig
    for _,e in ipairs({middle,off}) do
        local row=opt(farm.scan(a),"farm_level")
        assert(row and row.target_guid==e.GUID)
        local q={args={plot_id=row.id}}
        assert(farm.run(a,q))
        local act=q.job.level_action
        act.doer,act.invobject=a,dig
        hand=bag.farm_hoe
        assert(not act.action.fn(act))
        hand=dig
        assert(act.action.fn(act) and not act.action.fn(act))
        assert(farm.progress(a,q.job)=="completed")
        assert(not farm.run(a,{args={plot_id=row.id}}))
    end
    assert(spent==2 and farm.scan(a).need_hoe)
    hand=bag.farm_hoe
    local passer=entity(1400,"wendy")
    function passer:HasTag(tag) return tag=="player" end
    passer.x,passer.z=-1.3,-1.3
    table.insert(objects,passer)
    local moving=farm.scan(a)
    local free=opt(moving,"farm_till")
    assert(moving.grid[1].occupied_now and free and (free.x~=passer.x or free.z~=passer.z))
    table.remove(objects)
    local seen={}
    for i=1,9 do
        r=farm.scan(a)
        local t=opt(r,"farm_till")
        assert(t and not opt(r,"farm_sow") and not opt(r,"farm_level"))
        assert(r.grid[1].aligned==i-1 and not seen[t.id])
        assert(t.tile_x==r.grid[1].x and t.tile_z==r.grid[1].z)
        seen[t.id]=true
        local q={args={plot_id=t.id}}
        assert(farm.run(a,q))
        soil(1310+i,t.x,t.z)
        assert(farm.progress(a,q.job)=="completed")
        if i==4 then
            a.x=7
            local away=farm.scan(a)
            assert(not opt(away,"farm_sow") and not opt(away,"farm_till"))
            a.x=0
            farm=require("jev_home_farm").new(G,E,push)
        end
    end
    r=farm.scan(a)
    local sow=opt(r,"farm_sow")
    assert(sow and r.grid[1].aligned==9 and not opt(r,"farm_till"))
    assert(sow.tile_x==r.grid[1].x and sow.tile_z==r.grid[1].z)
    own("tomato_seeds",4,{farmplantable={}})
    own("potato_seeds",4,{farmplantable={}})
    local explicit={}
    for _,row in ipairs(farm.scan(a).options) do
        if row.action=="farm_sow" and row.seed=="tomato_seeds" then
            assert(not explicit[row.cell] and row.tile_x==0 and row.tile_z==0)
            explicit[row.cell]=row.id
        end
    end
    for i=1,9 do assert(explicit[i]) end
    assert(farm.run(a,{args={plot_id=explicit[9]}}))
    local crop=G.Ents[sow.target_guid]
    passer.x,passer.z=crop.x,crop.z
    table.insert(objects,passer)
    moving=farm.scan(a)
    assert(moving.grid[1].occupied_now and opt(moving,"farm_sow").target_guid~=sow.target_guid)
    assert(not farm.run(a,{args={plot_id=explicit[sow.cell]}}))
    bag.tomato_seeds,bag.potato_seeds=nil,nil
    table.remove(objects)
    assert(opt(farm.scan(a),"farm_sow").target_guid==sow.target_guid)
    crop.prefab="farm_plant_randomseed"
    crop.plant_def={is_randomseed=true}
    function crop:HasTag(tag) return tag=="farm_plant" end
    r=farm.scan(a)
    assert(r.grid[1].crops==1 and opt(r,"farm_sow") and not opt(r,"farm_level"))
    crop.x=crop.x+.22
    r=farm.scan(a)
    assert(r.grid[1].phase=="wait_harvest" and not opt(r,"farm_sow") and not opt(r,"farm_level"))
    for _,v in ipairs(objects) do G.Ents[v.GUID]=nil end
    G.ActionHandler=oldaction
    inv.GetEquippedItem=oldhand
    objects,occupied={},{}
end
objects=plants
plants[1].plant_def={product="potato",nutrient_consumption={0,0,4}}
plants[2].plant_def={product="tomato",nutrient_consumption={2,2,0}}
for _,p in ipairs(plants) do G.Ents[p.GUID]=p end
own("glommerfuel",1,{fertilizer={nutrients={8,8,8}},deployable={CanDeploy=yes}})
own("spoiled_fish_small",1,{fertilizer={nutrients={8,0,0}},deployable={CanDeploy=yes}})
local function feed()
    for _,opt in ipairs(farm.scan(a).options) do
        if opt.action=="farm_feed" then
            local q={args={plot_id=opt.id}}
            assert(farm.run(a,q) and q.job.action=="deploy")
            return opt.material
        end
    end
end
assert(not feed())
nutrients={0,20,20}
assert(feed()=="spoiled_fish_small")
nutrients={0,0,0}
assert(feed()=="glommerfuel")
do
    local map=G.TheWorld.Map
    local old=G.TheWorld.components.farming_manager
    G.TheWorld.Map={
        GetTileCenterPoint=function(_,x) return (x>2 and 4 or 0),0,0 end,
        GetTileAtPoint=function(_,x,_,z) return (x==0 or x==4) and z==0 and 5 or 0 end,
        GetTileCoordsAtPoint=function(_,x) return (x>2 and 2 or 1),1 end}
    G.TheWorld.components.farming_manager={GetTileNutrients=function() return 0,0,0 end,IsSoilMoistAtPoint=no}
    local can=own("wateringcan",1,{wateryprotection={},finiteuses={GetUses=function() return 4 end}})
    function can:HasTag(k) return k=="wateringcan" end
    plants[2].x=4
    plants[1].components.growable={stage=2,GetCurrentStageData=noop}
    plants[1].components.farmplantstress={stress_points=1}
    local r=farm.scan(a)
    local waters,feeds={},{}
    for _,row in ipairs(r.options) do
        if row.action=="farm_water" then waters[row.tile_x]=true end
        if row.action=="farm_feed" then feeds[row.tile_x]=true end
    end
    assert(waters[0] and waters[4] and feeds[0] and feeds[4])
    do
        local oldhand,oldEquip=inv.GetEquippedItem,inv.Equip
        local hand,swaps=entity(90,"farm_hoe"),0
        inv.GetEquippedItem=function() return hand end
        inv.Equip=function(_,i) swaps=swaps+1;hand=i end
        can.components.equippable={equipslot=G.EQUIPSLOTS.HANDS}
        G.ACTIONS.POUR_WATER_GROUNDTILE="pour"
        local passed
        local watering=require("jev_home_farm").new(G,E,function(actor,job,act)
            assert(hand==can and act.item==can and act.action=="pour" and act.validfn())
            passed=act
            return push(actor,job,act)
        end)
        local function pour()
            return watering.start(a,{op="farm_water",args={target_guid=plants[1].GUID}})
        end
        assert(pour() and swaps==1)
        assert(pour() and swaps==1)
        hand=entity(91,"torch")
        assert(not passed.validfn() and not pour() and hand.prefab=="torch" and swaps==1)
        hand=nil
        inv.Equip=no
        assert(not pour())
        inv.GetEquippedItem,inv.Equip=oldhand,oldEquip
    end
    assert(r.giant_checks[1].stage==2 and r.giant_checks[1].cell==5 and r.giant_checks[1].dry)
    assert(r.giant_checks[2].tile_x==4 and r.grid[2].demand[1]==2)
    plants[1].components.growable.stage=3
    assert(farm.scan(a).giant_checks[1].stage==3)
    plants[1].components.growable,plants[1].components.farmplantstress=nil,nil
    do
        local e=plants[1]
        local oldname,days,output=e.prefab,G.TheWorld.state.cycles,G.print
        local logs={}
        G.print=function(line) logs[#logs+1]=line end
        e.prefab="farm_plant_potato"
        e.plant_def.product_oversized="potato_oversized"
        G.TheWorld.state.cycles=8
        e.components.pickable={CanBePicked=yes,IsStuck=no}
        local stage={name="growing"}
        e.components.growable={GetCurrentStageData=function()return stage end}
        e.is_oversized=true
        farm.scan(a)
        assert(#logs==0)
        e.is_oversized=false
        stage.name="full"
        farm.scan(a)
        assert(#logs==0)
        e.is_oversized=true
        local verified=farm.scan(a).verified
        farm.scan(a)
        assert(#logs==1 and logs[1]:find("mature_giant day=9 product=potato_oversized",1,true))
        assert(verified.last_plots[1].cells[1]=="5:potato:giant")
        e.components.growable,e.components.pickable,e.is_oversized=nil,nil,nil
        e.plant_def.product_oversized=nil
        e.prefab,G.TheWorld.state.cycles,G.print=oldname,days,output
    end
    bag.wateringcan=nil
    plants[2].x=0
    G.TheWorld.Map=map
    G.TheWorld.components.farming_manager=old
end

local picked={native_succeeded=true,op="farm_pick",product="tomato",before=0}
assert(farm.progress(a,picked)=="failed")
own("tomato",1)
assert(farm.progress(a,picked)=="completed")
assert(farm.progress(a,picked)=="completed")
assert(farm.scan(a).verified.harvest.tomato==1)
G.TheWorld.state.cycles=5
a._jev_garden_record.farm_tend=1
assert(not farm.scan(a).verified.care_day)
nutrients={99,99,99}
assert(farm.scan(a).verified.care_day==6)
nutrients={0,0,0}
assert(not farm.scan(a).verified.care_day)
-- Same-world reload keeps same-camp garden history; moving camp or foreign owner starts clean.
a._jev_companion_id="buddy2"
a._jev_companion_created_for="KU_HOST"
a._jev_companion_owner="KU_HOST"
local sowed={native_succeeded=true,op="farm_sow",args={seed="potato_seeds"},before=1,fx=0,fz=0,plant="farm_plant_potato"}
own("potato_seeds",1,{farmplantable={}})
objects=plants
plants[1].prefab="farm_plant_potato"
bag.potato_seeds=nil
assert(farm.progress(a,sowed)=="completed")
assert(farm.scan(a).verified.specialty_sown.potato_seeds==1)
assert(farm.scan(a).verified.last_seen_plants==2)
assert(farm.scan(a).verified.last_seen_counts.potato==1)
local saved_bins,saved_refs=farm.save_bins(a,"KU_HOST")
assert(type(saved_bins)=="table" and type(saved_refs)=="table" and saved_bins.garden.harvest.tomato==1)
local reloaded=entity(2,"wickerbottom")
reloaded._jev_companion_id="buddy2"
reloaded._jev_companion_created_for="KU_HOST"
reloaded._jev_companion_owner="KU_HOST"
reloaded._jev_companion_slot={id="buddy2"}
reloaded._jev_companion_places={home={anchor_id="lab_reloaded",x=1,z=1},rows={lab_reloaded={guid=100}}}
reloaded.components.inventory=inv
farm.load_bins(reloaded,"KU_HOST",saved_bins,{})
local after_reload=farm.scan(reloaded)
assert(after_reload.verified.restored_from_save==true)
assert(after_reload.verified.harvest.tomato==1)
assert(after_reload.verified.specialty_sown.potato_seeds==1)
-- Relocated camp far from saved home must not inherit old camp history.
local moved=entity(3,"wickerbottom")
moved._jev_companion_id="buddy2"
moved._jev_companion_created_for="KU_HOST"
moved._jev_companion_owner="KU_HOST"
moved._jev_companion_slot={id="buddy2"}
moved._jev_companion_places={home={anchor_id="lab_far",x=40,z=40},rows={lab_far={guid=100}}}
moved.components.inventory=inv
farm.load_bins(moved,"KU_HOST",saved_bins,{})
local moved_view=farm.scan(moved)
assert(not moved_view.verified.harvest.tomato and not moved_view.verified.restored_from_save)
assert(moved_view.away_unobserved==true)
local w=G.TheWorld
w.ListenForEvent=noop
w.RemoveEventCallback=noop
function w:DoPeriodicTask(_,fn) w.tick=fn;return {Cancel=noop} end
G.ThePlayer=entity(51,"wendy")
G.ThePlayer.HUD={}
G.TheNet={IsDedicated=no}
G.TheInput={AddKeyUpHandler=noop}
G.TheCamera={target=G.ThePlayer,SetTarget=function(self,t) self.target=t end,Snap=noop}
a._jev_companion_displayname={value=function() return "小克" end}
a.IsAsleep=no
a.entity={IsVisible=yes}
a.GetDistanceSqToInst=function() return 4 end
objects={a}
local c=require("jev_buddy_camera").install(G)
assert(c.select("auto",true))
now=179
w.tick()
assert(G.TheCamera.target==G.ThePlayer)
now=180
w.tick()
assert(G.TheCamera.target==a)
now=195
objects={}
w.tick()
assert(G.TheCamera.target==G.ThePlayer)
objects={a}
now=203
w.tick()
assert(G.TheCamera.target==G.ThePlayer)
now=360
w.tick()
assert(G.TheCamera.target==a)
assert(c.select("off") and c.manual)
print("seed trials, native plots, fertilizer, cage and camera checks passed")
