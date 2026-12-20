-- Read the public Bot API before casting once in each fixed test window.
local previous, pending, request = 0, nil, nil
local run = require(GetScriptDirectory() .. "/run_id")
local function read(obj, method, ...)
    if not obj or type(obj[method]) ~= "function" then return "-" end
    local ok, value = pcall(obj[method], obj, ...)
    if not ok or value == nil then return "-" end
    if type(value)=="boolean" then return value and "1" or "0" end
    return tostring(value)
end

function Think()
    if GetGameState() ~= GAME_STATE_GAME_IN_PROGRESS then return end
    local b,t = GetBot(), DotaTime()
    local id = b:GetPlayerID()
    if id~=1 and id~=2 then return end
    if pending then
        local cd = pending:GetCooldownTimeRemaining()
        if cd>0 then
            print(string.format("MIND_DYN_REMAIN %d %d %.3f %.3f",previous,id,t,cd))
            pending=nil
        end
    end
    if request then
        local r=request
        if RealTime()-r.sent >= 0.150 then error("dynamic reply expired") end
        if not r.body then return end
        if r.body:sub(1,#r.prefix)~=r.prefix or r.body:sub(-1)~='"' then error("foreign reply") end
        local result = r.body:sub(#r.prefix+1,-2)
        print(string.format("MIND_DYN_REPLY %d %d %.3f %s",previous,id,t,result))
        request=nil
        if not r.q:IsFullyCastable() or not r.u:CanBeSeen() then error("invalid dynamic cast") end
        pending=r.q
        -- Fixed interventions, including the out-of-range controls. No outcome in the request.
        if id==1 then b:Action_UseAbilityOnEntity(r.q,r.u) else b:Action_UseAbility(r.q) end
        return
    end
    local round = math.floor((t-(id==1 and 2 or 3.5))/7)+1
    if round<=previous or round>12 then return end
    local u
    for _,v in ipairs(GetUnitList(UNIT_LIST_ENEMY_HEROES)) do
        if v and not v:IsNull() and v:CanBeSeen() and v:GetPlayerID()==6 then u=v end
    end
    if not u then return end
    previous=round
    local q = b:GetAbilityByName(id==1 and "bane_brain_sap" or "axe_berserkers_call")
    local talent = b:GetAbilityByName(id==1 and "special_bonus_unique_bane_2" or "special_bonus_unique_axe_2")
    if id==2 and round==12 then
        local n=0
        for slot=0,25 do
            local skill=b:GetAbilityInSlot(slot)
            if skill and skill:IsTalent() then
                n=n+1
                if n==7 then
                    print("MIND_TALENT_READ "..skill:GetName().." "..read(skill,"GetLevel")..
                        " "..read(skill,"GetSpecialValueInt","value"))
                    break
                end
            end
        end
    end
    local lens,core=0,0
    for slot=0,5 do
        local item=b:GetItemInSlot(slot)
        if item and item:GetName()=="item_aether_lens" then
            lens=read(item,"GetSpecialValueInt","cast_range_bonus")
        elseif item and item:GetName()=="item_octarine_core" then
            core=read(item,"GetSpecialValueInt","bonus_cooldown")
        end
    end
    local values = {round,id,string.format("%.3f",t),q:GetLevel(),
        read(q,"GetSpecialValueInt",id==1 and "brain_sap_damage" or "radius"),
        read(q,"GetSpecialValueFloat",id==1 and "shard_radius" or "duration"),
        read(q,"GetCastRange"),read(q,"GetCooldown"),lens,
        core,read(b,"HasScepter"),read(talent,"GetLevel"),
        string.format("%.1f",GetUnitToUnitDistance(b,u))}
    print("MIND_DYN_BOT "..table.concat(values," "))
    local prefix=string.format('"%s %d %d ',run,id,round)
    local r={prefix=prefix,sent=RealTime(),q=q,u=u}
    request=r
    local http=CreateHTTPRequest(":4101")
    local data=table.concat({values[4],values[5],values[7],values[8],lens,core}," ")
    http:SetHTTPRequestRawPostBody("application/json",prefix .. data .. '"')
    http:Send(function(reply) r.body=reply and reply.Body end)
end
