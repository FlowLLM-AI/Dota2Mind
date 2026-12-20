-- History is per hero and per life. Never retain a creep that went out of sight.
local M = {}
local history, health = {}, {}
local exposedUntil = -1

function M.reset()
    history,health={},{}
    exposedUntil = -1
end

-- Record only request samples. A callback may veto a stale order but must not
-- extend the window with information absent from the replay.
function M.exposed(t,data,record)
    local ms = math.floor(t*1000+0.5)
    if ms<720000 then return false end
    local enemies,allies = data[2],data[3]
    local alone = allies==0 and (data[21]==1 or data[17]<=700 or data[19]>0 or data[20]>0)
    local threat = enemies>0 and (alone or enemies>allies+1)
    if record and threat then exposedUntil=ms+2500 end
    return threat or ms<exposedUntil
end

function M.damage(t,hp)
    while health[1] and health[1].t < t-1.05 do table.remove(health,1) end
    if not health[1] or t-health[#health].t>=0.08 then
        health[#health+1]={t=t,hp=hp}
    end
    return math.max(0,health[1].hp-hp)
end

-- Use only observed health changes. Large spikes cannot be extrapolated indefinitely.
function M.creep(b,t,creeps,visible)
    local nextHistory={}
    local wanted,score,last,forecast
    for _,u in ipairs(creeps) do
        if visible(u) then
            local hp=u:GetHealth()
            local samples=history[u] or {}
            nextHistory[u]=samples
            while samples[1] and samples[1].t<t-0.75 do table.remove(samples,1) end
            samples[#samples+1]={t=t,hp=hp}
            local dt=t-samples[1].t
            local rate=dt>=0.18 and math.max(0,(samples[1].hp-hp)/dt) or 0
            local damage=u:GetActualIncomingDamage(b:GetAttackDamage(),DAMAGE_TYPE_PHYSICAL)
            local distance=GetUnitToUnitDistance(b,u)
            local walk=math.max(0,distance-b:GetAttackRange())/math.max(1,b:GetCurrentMovementSpeed())
            local eta=math.min(1.2,b:GetAttackPoint()+walk)
            local predicted=hp-math.min(rate*eta,damage*1.5)
            if predicted>0 then
                local lethal=predicted<=damage and walk<=0.85
                local cost=(lethal and 0 or 10000)+predicted+distance*0.08
                if not score or cost<score then
                    wanted,score,last,forecast=u,cost,lethal,lethal and hp>damage
                end
            end
        end
    end
    history=nextHistory
    return wanted,last,forecast
end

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

-- Select a wave already on our half. Never chase a distant advancing wave.
function M.wave(b,home,creep)
    if creep then
        if GetUnitToLocationDistance(creep,home)<=10000 then return creep:GetLocation() end
        return nil
    end
    local point,cost
    for _,lane in ipairs({LANE_TOP,LANE_MID,LANE_BOT}) do
        local pos=GetLaneFrontLocation(TEAM_RADIANT,lane,-80)
        if pos and IsLocationPassable(pos) then
            local x,y=pos.x-home.x,pos.y-home.y
            local d=GetUnitToLocationDistance(b,pos)
            if x*x+y*y<=9500*9500 and d<4200 and (not cost or d<cost) then
                point,cost=pos,d
            end
        end
    end
    return point
end

function M.item(b,name)
    if b:IsMuted() then return end
    for slot=0,5 do
        local a=b:GetItemInSlot(slot)
        if a and a:GetName()==name and a:IsFullyCastable() then return a end
    end
end

function M.landingSafe(b,u)
    local point=u:GetLocation()
    if not point or not IsLocationPassable(point) then return false end
    for _,tower in ipairs(b:GetNearbyTowers(1600,true) or {}) do
        if not tower:IsNull() and tower:CanBeSeen() and tower:IsAlive()
            and GetUnitToLocationDistance(tower,point)<tower:GetAttackRange()+140 then return false end
    end
    return true
end

return M
