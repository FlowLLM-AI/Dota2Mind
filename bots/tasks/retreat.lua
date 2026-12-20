-- Recovery, tower aggro and recent contact are local to one hero's life.
local M = {}
M.__index = M

function M.new()
    local self=setmetatable({},M)
    self:reset(-1000)
    return self
end

function M:reset(t)
    self.health={}
    self.clearAfter=t
    self.exposedUntil=-1
    self.recovering=false
end

function M:damage(t,hp)
    local health=self.health
    while health[1] and health[1].t < t-1.05 do table.remove(health,1) end
    if not health[1] or t-health[#health].t>=0.08 then
        health[#health+1]={t=t,hp=hp}
    end
    return math.max(0,health[1].hp-hp)
end

-- Do not enter tower range behind a single dying creep. Wait for another
-- wave, and leave a short gap before re-engaging after taking aggro.
function M:towerRisk(b,towers,t,visible)
    for _,tower in ipairs(towers) do
        if tower and not tower:IsNull() and tower:CanBeSeen() and tower:IsAlive() then
            local aggro = tower:GetAttackTarget()
            if aggro==b then self.clearAfter=t+3 end
            local cover, tanking = 0, false
            for _,u in ipairs(b:GetNearbyLaneCreeps(1400,false) or {}) do
                if visible(u) and GetUnitToUnitDistance(u,tower)<=tower:GetAttackRange() then
                    cover = cover+1
                    if u==aggro then tanking=true end
                end
            end
            if not tanking or cover<2 then return true end
        end
    end
    return t<self.clearAfter
end

function M:updateRecovery(c)
    self.recovering=c.hp<=22 or (c.hp<=32 and (c.enemies>0 or c.loss>0))
        or (self.recovering and c.hp<75)
end

-- Record only outgoing request samples. The callback may veto a stale order
-- but must not extend the window using an unlogged observation.
function M:exposed(t,c,record)
    local ms=math.floor(t*1000+0.5)
    if ms<720000 then return false end
    local alone=c.allies==0 and (c.deep or math.floor(c.distance)<=700 or c.focus>0 or c.loss>0)
    local threat=c.enemies>0 and (alone or c.enemies>c.allies+1)
    if record and threat then self.exposedUntil=ms+2500 end
    return threat or ms<self.exposedUntil
end

function M:emergency(c,leaving,healing)
    return (self.recovering and not healing) or (c.tower and not leaving)
end

function M.unsafeToEngage(c)
    local alone=c.enemies>0 and c.allies==0 and (c.deep or c.hp<60 or c.enemies>1)
    local guard=c.recent and (c.allies==0 or (c.allies==1 and c.enemies~=1))
    return alone or guard
end

return M
