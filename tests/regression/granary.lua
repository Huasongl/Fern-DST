local Farm=require("jev_home_farm")
local Storage=require("jev_companion_storage")
for _,b in ipairs({{x=4,z=0},{x=0,z=4}}) do
    local a={x=0,z=0}
    local all={}
    for _,points in ipairs({Farm.paired_points(a,b),Farm.paired_points(b,a)}) do
        local counts={potato=0,pumpkin=0,garlic=0}
        for _,p in ipairs(points) do
            counts[p.crop]=counts[p.crop]+1
            all[#all+1]=p
        end
        assert(counts.garlic==2 and counts.potato==4 and counts.pumpkin==4)
    end
    for _,p in ipairs(all) do
        local family=0
        for _,q in ipairs(all) do
            local sq=(p.x-q.x)^2+(p.z-q.z)^2
            assert(p==q or sq>=1.25^2)
            if p.crop==q.crop and sq<=16 then family=family+1 end
        end
        assert(family>=4)
    end
end
local function yes() return true end
local function no() return false end
local function store(n)
    local s={slots={},numslots=n,CanTakeItemInSlot=yes,IsOpenedByOthers=no}
    function s:Open() self.open=true end
    function s:Close() self.open=false end
    function s:IsOpenedBy() return self.open end
    function s:GiveItem(i,k) self.slots[k]=i;i.components.inventoryitem.owner=self end
    function s:RemoveItem(i)
        for k,v in pairs(self.slots) do
            if v==i then self.slots[k]=nil;i.components.inventoryitem.owner=nil;return i end
        end
    end
    return s
end
for _,kind in ipairs({"zx_granary_veggie","zx_granary_meat"}) do
    local c,inv=store(50),store(3)
    local box={GUID=14,prefab=kind,components={container=c},IsValid=yes,HasTag=no}
    local a={_jev_companion_owner="team",components={inventory=inv}}
    local e={position=function() return 0,0 end,distance=function() return 1 end,stop=no}
    local s=Storage.new({Ents={[14]=box}},e)
    local r={}
    local function snapshot() return s.snapshot(a,{box},r).containers[1] end
    local food=kind=="zx_granary_veggie" and "pumpkin" or "meat"
    local function job(op) return {op=op,args={task_key=op,prefab=food,total_count=1,container_guid=14}} end
    assert(not snapshot() and not s.start(a,job("deposit"),r))
    Storage.attach_granary(box)
    Storage.mark_granary(a,box)
    local data={}
    box:OnSave(data);box._jev_granary_owner=nil;box:OnLoad(data)
    a._jev_companion_owner="other";assert(not snapshot());a._jev_companion_owner="team"
    local function item(k) return {GUID=k,prefab=food,components={inventoryitem={}},IsValid=yes,HasTag=no} end
    for i=1,49 do c:GiveItem(item(100+i),i) end
    inv:GiveItem(item(200),1)
    c.IsOpenedByOthers=yes
    assert(not snapshot().contents_known and not s.start(a,job("deposit"),r))
    c.IsOpenedByOthers=no
    local function run(op)
        local q=job(op)
        assert(s.start(a,q,r))
        return s.progress(a,q,r)
    end
    c.CanTakeItemInSlot=no
    assert(run("deposit")=="failed" and inv.slots[1])
    c.CanTakeItemInSlot=yes
    assert(run("deposit")=="completed")
    local view=snapshot()
    assert(view.team_granary and view.items_complete and view.items[50].slot==50 and view.free_slots==0)
    assert(run("withdraw")=="completed" and inv.slots[1])
    assert(run("withdraw")=="completed" and snapshot().free_slots==1)
end
