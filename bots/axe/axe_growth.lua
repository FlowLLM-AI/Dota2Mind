-- Optional progression policy. Let the engine gate each upgrade.
local M = {}
local talents = {
    {10, "special_bonus_unique_axe_8", "special_bonus_unique_axe_culling_blade_speed_duration"},
    {15, "special_bonus_unique_axe_7", "special_bonus_unique_axe"},
    {20, "special_bonus_strength_15", "special_bonus_unique_axe_4"},
    {25, "special_bonus_unique_axe_2", "special_bonus_unique_axe_5"},
}

function M.choices(b,skills)
    local level = b:GetLevel()
    local choices = {skills[1]}
    for i,pair in ipairs(talents) do
        if level >= pair[1] then
            local a, other = b:GetAbilityByName(pair[2]), b:GetAbilityByName(pair[3])
            if a and other then
                if a:GetLevel()==0 and other:GetLevel()==0 then
                    choices[#choices+1] = pair[2]
                elseif level>=26+i and (a:GetLevel()==0 or other:GetLevel()==0) then
                    choices[#choices+1] = a:GetLevel()==0 and pair[2] or pair[3]
                end
            end
        end
    end
    -- In build 27523821 there were no new spendable points at 15 or 20.
    -- Keep the ultimate and unlocked talents eligible even when banking points.
    local reserve = 0
    if level>=13 and level<20 then reserve = level==14 and 2 or 1 end
    if b:GetAbilityPoints()>reserve then
        for i=2,#skills do choices[#choices+1] = skills[i] end
        choices[#choices+1] = "special_bonus_attributes"
    end
    return choices
end

function M.equip(b)
    if b:IsCastingAbility() or b:IsChanneling() or b:IsUsingAbility() or b:IsStunned()
        or b:WasRecentlyDamagedByAnyHero(5) or #b:GetNearbyHeroes(1200,true,BOT_MODE_NONE)>0 then return end
    local empty, blade, bracer
    for i=0,5 do
        local item = b:GetItemInSlot(i)
        if not item then empty = i
        elseif item:GetName()=="item_quelling_blade" then blade = i
        elseif item:GetName()=="item_bracer" then bracer = i end
    end
    local dest = empty or blade or bracer
    if not dest then return end
    for i=6,8 do
        local item = b:GetItemInSlot(i)
        if item and (item:GetName()=="item_sange_and_yasha" or item:GetName()=="item_basher") then
            b:ActionImmediate_SwapItems(i,dest)
            return
        end
    end
end

return M
