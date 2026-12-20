-- A visible target and own stats only. Engine damage helpers are logged as controls, never sent.
local run = require(GetScriptDirectory() .. "/run_id")
local previous,seq=0,0
local lastHp, lastTime
local function read(u, name, ...)
    if not u[name] then return "-" end
    local ok,v=pcall(u[name],u,...)
    return ok and tostring(v) or "-"
end
function Think()
    if GetGameState()~=GAME_STATE_GAME_IN_PROGRESS then return end
    local b,t=GetBot(),DotaTime()
    local i=math.floor((t-2)/6)+1
    if i<=previous or i>10 or b:GetPlayerID()~=(i<8 and 1 or 2) then return end
    for _,u in ipairs(GetUnitList(UNIT_LIST_ENEMY_HEROES)) do
        if u and not u:IsNull() and u:CanBeSeen() and u:GetPlayerID()==6 then
            -- Reject a transient one-tick regen sample during the controlled health clamp.
            if not lastTime or t-lastTime>0.08 or u:GetHealth()~=lastHp then
                lastTime,lastHp=t,u:GetHealth()
                return
            end
            previous=i
            local v={i,t,u:GetHealth(),read(u,"GetArmor"),read(u,"GetMagicResist"),read(b,"GetSpellAmp"),
                u:HasModifier("modifier_item_pipe_barrier") and 1 or 0,
                u:HasModifier("modifier_dazzle_shallow_grave") and 1 or 0,
                read(u,"GetActualIncomingDamage",300,DAMAGE_TYPE_PHYSICAL),
                read(u,"GetActualIncomingDamage",300,DAMAGE_TYPE_MAGICAL),
                read(u,"GetActualIncomingDamage",300,DAMAGE_TYPE_PURE)}
            local id=b:GetPlayerID()
            local q=assert(b:GetAbilityByName(id==1 and "bane_brain_sap" or "axe_culling_blade"))
            seq=seq+1
            local prefix=string.format('"%s %d %d ',run,id,seq)
            local kaya=0
            for slot=0,5 do
                local item=b:GetItemInSlot(slot)
                if item and item:GetName()=="item_kaya" then
                    kaya=read(item,"GetSpecialValueInt","spell_amp")
                end
            end
            local input=table.concat({q:GetLevel(),v[3],v[4],v[5],v[6],v[7],v[8],kaya}," ")
            print(string.format("MIND_DMG %d %.3f %d %s %s %s %s",i,t,id,input,v[9],v[10],v[11]))
            local req=CreateHTTPRequest(":4101")
            local sent=RealTime()
            req:SetHTTPRequestRawPostBody("application/json",prefix..input..'"')
            req:Send(function(reply)
                local body=reply and reply.Body or ""
                if RealTime()-sent>=0.150 or body:sub(1,#prefix)~=prefix or body:sub(-1)~='"' then
                    print("MIND_ERROR invalid damage reply")
                    return
                end
                print(string.format("MIND_PRED %d %.3f %s",i,DotaTime(),body:sub(#prefix+1,-2)))
            end)
        end
    end
end
