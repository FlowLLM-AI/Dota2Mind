-- Short local detours only. Never query an unseen enemy or change the high-level action.
local M = {}
M.__index=M

function M.new()
    return setmetatable({side=0,untilTime=-1},M)
end

function M:reset()
    self.side,self.untilTime,self.step=0,-1,nil
end

local function distance(x,y)
    return math.sqrt(x*x+y*y)
end

-- Smallest gap to any visible enemy along the proposed straight segment.
local function gap(p,x,y,enemies)
    local best=math.huge
    for _,u in ipairs(enemies) do
        local dx,dy=u.x-p.x,u.y-p.y
        local k=math.max(0,math.min(1,(dx*x+dy*y)/(x*x+y*y)))
        best=math.min(best,distance(dx-k*x,dy-k*y))
    end
    return best
end

local function safe(p,x,y,towers)
    for i=1,4 do
        local q=Vector(p.x+x*i/4,p.y+y*i/4,p.z)
        if not IsLocationPassable(q) then return false end
        for _,tower in ipairs(towers) do
            if GetUnitToLocationDistance(tower,q)<tower:GetAttackRange()+140 then return false end
        end
    end
    return true
end

function M:choose(p,home,enemies,towers,t)
    local x,y=home.x-p.x,home.y-p.y
    local d=distance(x,y)
    if #enemies==0 or d<800 then return home,0,0 end
    x,y=x*480/d,y*480/d
    local direct=gap(p,x,y,enemies)
    local best,angle,gain,score=home,0,0,0
    for _,deg in ipairs({40,-40,65,-65}) do
        local c,s=math.cos(math.rad(deg)),math.sin(math.rad(deg))
        local dx,dy=x*c-y*s,x*s+y*c
        local extra=gap(p,dx,dy,enemies)-direct
        local value=extra-0.35*(480-480*c)
        if t<self.untilTime and deg*self.side<0 then value=value-100 end
        if extra>=80 and value>score and safe(p,dx,dy,towers) then
            best,angle,gain,score=Vector(p.x+dx,p.y+dy,p.z),deg,extra,value
        end
    end
    if angle~=0 then self.side,self.untilTime=angle,t+1.2 end
    return best,angle,gain
end

function M:issue(b,home,mode,t,key,action,log)
    local p=b:GetLocation()
    local enemies,towers={},{}
    for _,u in ipairs(b:GetNearbyHeroes(1150,true,BOT_MODE_NONE) or {}) do
        if not u:IsNull() and u:CanBeSeen() and u:IsAlive() then
            enemies[#enemies+1]=u:GetLocation()
        end
    end
    if #enemies>0 then
        for _,u in ipairs(b:GetNearbyTowers(1600,true) or {}) do
            if not u:IsNull() and u:CanBeSeen() and u:IsAlive() then towers[#towers+1]=u end
        end
    end
    local candidate,angle,gain=self:choose(p,home,enemies,towers,t)
    local applied=mode=="live" and angle or 0
    b:Action_MoveToLocation(applied~=0 and candidate or home)
    log(string.format("MIND_ROUTE %s %.3f %s %d %d %d %.1f %.1f %.1f",key,t,action,
        #enemies,angle,applied,gain,p.x,p.y))
    self.step={key=key,at=t}
end

-- Sample before another move can supersede this one. Death leaves a missing sample.
function M:sample(b,t,log)
    local step=self.step
    if not step or t-step.at<0.30 then return end
    local p=b:GetLocation()
    log(string.format("MIND_STEP %s %.3f %.1f %.1f",step.key,t,p.x,p.y))
    self.step=nil
end

return M
