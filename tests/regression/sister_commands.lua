-- Exercise the wheel through selection, validation and a confirmed effect.
local function no() return false end
local function yes() return true end
local p={IsValid=yes,HasTag=no,components={health={IsDead=no}},sg={HasStateTag=no}}
local a={prefab="wendy",components={ghostlybond={summoned=true,ghost=p},
    skilltreeupdater={IsActivated=yes},spellbookcooldowns={IsInCooldown=no}}}
local book={items={{label="hit"},{label="back"}},CanBeUsedBy=yes,
    SelectSpell=function(b,i) b.id=i return true end,GetSelectedSpell=function(b) return b.id end}
local f={prefab="abigail_flower",GUID=15,components={spellbook=book,aoespell={},
    inventoryitem={GetGrandOwner=function() return a end}}}
a.components.inventory={FindItem=function(_,fn) if fn(f) then return f end end}
local frog={GUID=33,prefab="frog",IsValid=yes,HasTag=no,components={combat={}},
    GetPosition=function() return {Get=function() return 1,0,2 end} end}
local near={frog}
local g={STRINGS={GHOSTCOMMANDS={ESCAPE="back",ATTACK_AT="hit"}},Ents={[33]=frog},
    TheSim={FindEntities=function() return near end},ACTIONS={CASTAOE=1,CAST_SPELLBOOK=2},
    BufferedAction=function(_,_,act,fl)
        assert(fl==f and book.id==act)
        return {AddSuccessAction=function(s,fn) s.done=fn end}
    end}
local api=require("jev_sister_commands").new(g,{},function(_,q,b) q.act=b return true end,yes)
local row=api.scan(a,{{guid=33}})
assert(row.escape and row.dash_targets[1]==33)
local q={args={sister_action="dash",target_guid=33}}
assert(api.start(a,q) and q.act.validfn())
near[2]={prefab="pigman",HasTag=no}
assert(not q.act.validfn())
near[2]=nil
p.sg.currentstate={name="abigail_attack_start"}
q.act.done()
local status,reason,data=api.progress(q)
assert(status=="completed" and reason=="abigail_dash" and data.target_guid==33)
q={args={sister_action="escape"}}
assert(api.start(a,q) and q.act.validfn())
p._is_transparent=true
q.act.done()
assert(api.progress(q)=="completed")
a.components.spellbookcooldowns.IsInCooldown=yes
assert(api.scan(a,{}).reason=="cooldown")
a.components.inventory=nil
assert(api.scan(a,{}).reason=="flower_missing")
