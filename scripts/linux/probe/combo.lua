-- The bot receives no case label. Ask for all three conditional forecasts.
local run=require(GetScriptDirectory().."/run_id")
local sent,previous=false,nil
function Think()
    if sent or GetGameState()~=GAME_STATE_GAME_IN_PROGRESS then return end
    local b,t=GetBot(),DotaTime()
    if b:GetPlayerID()~=1 or t<10 then return end
    local blade
    for _,u in ipairs(GetUnitList(UNIT_LIST_ALLIED_HEROES)) do
        if u:GetPlayerID()==2 then blade=u:GetAbilityByName("axe_culling_blade") end
    end
    if not blade then return end
    for _,u in ipairs(GetUnitList(UNIT_LIST_ENEMY_HEROES)) do
        if u and not u:IsNull() and u:CanBeSeen() and u:GetPlayerID()==6 then
            local hp=u:GetHealth()
            if previous~=hp then previous=hp; return end
            sent=true
            local input=table.concat({hp,u:GetMaxHealth(),b:GetAbilityByName("bane_brain_sap"):GetLevel(),
                blade:GetLevel(),u:HasModifier("modifier_dazzle_shallow_grave") and 1 or 0,
                u:HasModifier("modifier_item_pipe_barrier") and 1 or 0}," ")
            print(string.format("MIND_OBS %.3f %s",t,input))
            local prefix='"'..run..' 1 1 '
            local req=CreateHTTPRequest(":4101")
            req:SetHTTPRequestRawPostBody("application/json",prefix..input..'"')
            local start=RealTime()
            req:Send(function(reply)
                local body=reply and reply.Body or ""
                local dt=RealTime()-start
                if dt<0 or dt>=0.150 or body:sub(1,#prefix)~=prefix or body:sub(-1)~='"' then
                    print("MIND_ERROR invalid combo reply")
                    return
                end
                print(string.format("MIND_FORECAST %.3f %.5f %s",DotaTime(),dt,body:sub(#prefix+1,-2)))
            end)
            return
        end
    end
end
