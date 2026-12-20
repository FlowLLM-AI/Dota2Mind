-- Inserted in the same scope as observe.lua, only for the bounded API check.
local rawNearby = assert(require(GetScriptDirectory() .. "/FunLib/aba_global_overrides").mindNearby)
local useItems = X.ItemUsageThink
function ItemUsageThink()
    useItems()
    local self = GetBot()
    if not self or self:IsIllusion() then return end
    self.mindItemCount = (self.mindItemCount or 0) + 1
    self.mindItemSaw = self.mindAbilitySeq or 0
    self.mindItemOwner = self:GetPlayerID()
end
X.ItemUsageThink = ItemUsageThink

-- Compare repeated IDs as a multiset, never as persistent unit identities.
local function ids(units)
    if type(units) ~= "table" then return "nil" end
    local values = {}
    for _, u in pairs(units) do
        local value
        if not u or u:IsNull() then value = "null"
        elseif not u:CanBeSeen() then value = "hidden"
        elseif not u:IsAlive() then value = "dead"
        else value = tostring(u:GetPlayerID()) .. (u:IsInvulnerable() and "i" or "") end
        values[#values+1] = value
    end
    table.sort(values)
    return #values == 0 and "-" or table.concat(values, ",")
end

local function sampleAPI(self, t, seq)
    local id = self:GetPlayerID()
    local raw = ids(rawNearby(self, 1200, true, BOT_MODE_NONE))
    local method = ids(self:GetNearbyHeroes(1200, true, BOT_MODE_NONE))
    local filtered = ids(J.GetNearbyHeroes(self, 1200, true, BOT_MODE_NONE))
    record(string.format("MIND_API %d %.2f %s %s %s %d %d %d %d %d", id, t, raw, method,
        filtered, self:NumQueuedActions(), seq, self.mindItemCount or 0,
        self.mindItemSaw or 0, self.mindItemOwner or -1))
    self.mindAbilitySeq = seq
    if self:GetUnitName() == "npc_dota_hero_axe" then
        local q = self:GetAbilityByName("axe_berserkers_call")
        if not q then return record("MIND_ERROR missing_call") end
        record(string.format("MIND_AXE %d %.2f %d %d %s %.2f", id, t, q:GetLevel(),
            q:GetSpecialValueInt("radius"), tostring(q:IsFullyCastable()), q:GetCooldownTimeRemaining()))
    end
end
