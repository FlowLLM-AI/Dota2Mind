-- Each consumer owns its creep history. The caller supplies visibility and
-- the home position, and retains control of all attack/movement orders.
local M = {}
M.__index = M

function M.new()
    return setmetatable({history={}, safeAfter=-1000},M)
end

function M:reset(t)
    self.history={}
    self.safeAfter=t+4
end

-- Use only observed health changes. Large spikes cannot be extrapolated indefinitely.
function M:creep(b,t,creeps,visible)
    local nextHistory={}
    local wanted,score,last,forecast
    for _,u in ipairs(creeps) do
        if visible(u) then
            local hp=u:GetHealth()
            local samples=self.history[u] or {}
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
    self.history=nextHistory
    return wanted,last,forecast
end

-- Recheck only the original lane creep, after the caller's safety vetoes.
-- Never walk to a stale target or substitute another creep.
function M.finish(b,u,visible)
    if not u or u:IsNull() then return "gone" end
    if not visible(u) or u:IsAttackImmune() or b:IsDisarmed() then return "invalid" end
    if GetUnitToUnitDistance(b,u)>b:GetAttackRange() then return "far" end
    local hp=u:GetHealth()
    if hp<=0 or hp>u:GetActualIncomingDamage(b:GetAttackDamage(),DAMAGE_TYPE_PHYSICAL) then
        return "health"
    end
    return "ready"
end

-- Select a wave already on our half. Never chase a distant advancing wave.
function M.wave(b,home,creep)
    if creep then
        if GetUnitToLocationDistance(creep,home)<=10000 then return creep:GetLocation() end
        return nil
    end
    local point,cost
    for _,lane in ipairs({LANE_TOP,LANE_MID,LANE_BOT}) do
        local pos=GetLaneFrontLocation(GetTeam(),lane,-80)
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

function M:offerWave(b,home,creep,t,contact)
    if contact.enemies>0 or contact.tower or contact.loss>0 then self.safeAfter=t+4 end
    if contact.deep and t>=self.safeAfter and contact.hp>=60 and t>=720 then
        return M.wave(b,home,creep)
    end
end

return M
