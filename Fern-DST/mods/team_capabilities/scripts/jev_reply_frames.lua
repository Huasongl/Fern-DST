-- Server -> client only. Keep each string below the 64 KiB RPC limit.
-- A frame carries opaque JSON bytes. Decode only a complete, bounded reply.
local M={}
local PART=48000
local MAX_PARTS=6
local MAX_PENDING=12
local TTL=3
local serial=0

function M.send(body,emit)
    if #body<=PART then emit(body);return 1 end
    local count=math.ceil(#body/PART)
    if count>MAX_PARTS then return nil,"reply_too_large" end
    serial=serial+1
    local prefix="~jev1:"..serial..":"..count..":"..#body..":"
    local first=1
    for i=1,count do
        local last=math.min(i*PART,#body)
        -- Never cut a localized label in the middle of its UTF-8 bytes.
        while last>first and last<#body and body:byte(last+1)>=128 and body:byte(last+1)<192 do
            last=last-1
        end
        emit(prefix..i..":"..body:sub(first,last))
        first=last+1
    end
    return count
end

function M.receiver(clock)
    local pending={}
    return function(wire)
        if type(wire)~="string" or #wire>65536 then return nil,"invalid_frame" end
        local now=clock()
        local n=0
        for id,p in pairs(pending) do
            if now-p.at>=TTL then pending[id]=nil else n=n+1 end
        end
        if wire:sub(1,1)~="~" then return wire end
        local id,count,len,index,pos=wire:match("^~jev1:(%d+):(%d+):(%d+):(%d+):()")
        if not pos or pos>64 then return nil,"bad_header" end
        count,len,index=tonumber(count),tonumber(len),tonumber(index)
        if count<2 or count>MAX_PARTS or count~=math.ceil(len/PART)
            or index<1 or index>count or #wire<pos
            or math.abs(#wire-pos+1-math.min(PART,len-(index-1)*PART))>3 then
            return nil,"bad_size"
        end
        local p=pending[id]
        if not p then
            if n>=MAX_PENDING then return nil,"busy" end
            p={parts={},at=now,len=len,received=0}
            pending[id]=p
        end
        if p.len~=len then pending[id]=nil;return nil,"mixed_size" end
        local bytes=wire:sub(pos)
        if p.parts[index] then
            if p.parts[index]~=bytes then pending[id]=nil;return nil,"conflicting_part" end
            return
        end
        p.parts[index]=bytes
        p.received=p.received+1
        if p.received<count then return end
        pending[id]=nil
        local body=table.concat(p.parts)
        if #body~=len then return nil,"wrong_length" end
        return body
    end
end

return M
