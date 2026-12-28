package.path="Fern-DST/mods/team_capabilities/scripts/?.lua;"..package.path
local F=require("jev_reply_frames")
local now=0
local receive=F.receiver(function() return now end)
local function split(s)
    local frames={}
    local n=F.send(s,function(wire)
        assert(#wire<65536)
        frames[#frames+1]=wire
    end)
    assert(n==#frames)
    return frames
end
for _,size in ipairs({40,48000,48001,65535,65536,69841,96001,172000,288000}) do
    local s=string.rep("a",size)
    local parts=split(s)
    for i=#parts,2,-1 do assert(not receive(parts[i])) end
    assert(receive(parts[1])==s)
end
local first=string.rep("a",47999).."温蒂"..string.rep("草",24000)
local x,y=split(first),split(string.rep("b",71000))
assert(x[1]:sub(-1)=="a" and x[2]:find("温蒂"))
assert(not receive(x[2]) and not receive(y[1]) and not receive(x[2]))
assert(receive(y[2])==string.rep("b",71000))
assert(not receive(x[1]) and receive(x[3])==first)
local stale=split(first)
assert(not receive(stale[1]))
now=4
assert(not receive(stale[2]) and not receive(stale[3]))
assert(not receive("~jev1:1:9:400000:1:x") and not receive("~junk"))
assert(not F.send(string.rep("x",288001),function() error("oversize reply sent") end))
-- Exercise the actual polling code under a completely missing first response.
local sent={}
local c=require("jev_companion_client").new({nonce="test",now=function() return now end,
    send=function(q) sent[#sent+1]=q end})
c.token="bound"
c:tick()
now=now+1.1;c:tick()
assert(#sent==2 and sent[1].op=="state" and sent[2].seq>sent[1].seq)
local q=sent[2]
c:receive({id=q.id,seq=q.seq,op=q.op,status="completed",state={bound=true,token=c.token,version=2,revision=0}})
assert(c:ready() and not c.state_pending)
