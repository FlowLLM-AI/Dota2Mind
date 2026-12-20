local M = {}

-- Join a pair when possible. Avoid following a lone diver across the map.
function M.rally(b,home)
    local allies={}
    for _,u in ipairs(GetUnitList(UNIT_LIST_ALLIED_HEROES) or {}) do
        if not u:IsNull() and u:IsAlive() and not u:IsIllusion() and u:GetPlayerID()~=b:GetPlayerID()
            and u:GetHealth()>0.45*u:GetMaxHealth() and GetUnitToLocationDistance(u,home)>2000 then
            allies[#allies+1]=u
        end
    end
    local best,score
    for _,a in ipairs(allies) do
        local near=0
        for _,u in ipairs(allies) do
            if u~=a and GetUnitToUnitDistance(a,u)<1250 then near=near+1 end
        end
        local cost=GetUnitToUnitDistance(b,a)-near*5000
        if not score or cost<score then best,score=a,cost end
    end
    if best then return best:GetLocation() end
    return GetLaneFrontLocation(TEAM_RADIANT,LANE_MID,-1400)
end

function M.item(b,name)
    if b:IsMuted() then return end
    for slot=0,5 do
        local a=b:GetItemInSlot(slot)
        if a and a:GetName()==name and a:IsFullyCastable() then return a end
    end
end

return M
