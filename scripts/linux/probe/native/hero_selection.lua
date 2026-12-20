-- Same player slots as --api. Leave all other selection hooks to the game.
local heroes = {
    "antimage", "bane", "axe", "jakiro", "shadow_shaman",
    "kez", "lycan", "legion_commander", "mirana", "disruptor"
}

function Think()
    if GameTime() < 3 then return end
    for _, id in ipairs(GetTeamPlayers(GetTeam())) do
        if GetSelectedHeroName(id) == "" then
            SelectHero(id, "npc_dota_hero_" .. heroes[id + 1])
        end
    end
end
