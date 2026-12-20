-- A gap closer is useful only if the hero can also deliver the follow-up.
-- The adapter supplies range, readiness, support and health thresholds.
local M = {}

local function landingSafe(b,u)
    local point=u:GetLocation()
    if not point or not IsLocationPassable(point) then return false end
    for _,tower in ipairs(b:GetNearbyTowers(1600,true) or {}) do
        if not tower:IsNull() and tower:CanBeSeen() and tower:IsAlive()
            and GetUnitToLocationDistance(tower,point)<tower:GetAttackRange()+140 then return false end
    end
    return true
end

function M.canClose(b,u,c,range,entry)
    return not b:IsRooted() and c.nearby and c.hp>=entry.minHealth
        and c.allies+1>=c.enemies and c.distance>=entry.minDistance
        and c.distance<=math.min(entry.maxDistance,range) and landingSafe(b,u)
end

function M.landed(b,origin,minTravel)
    return GetUnitToLocationDistance(b,origin)>minTravel
end

function M.canFollow(b,u,range,minFraction)
    return GetUnitToUnitDistance(b,u)<=range and b:GetHealth()>=b:GetMaxHealth()*minFraction
end

return M
