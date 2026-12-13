local percent_bonus = 50
local movement_thirds = 3

local function percent(stat, against)
    return '+' .. percent_bonus .. '% ' .. stat .. ' against ' .. against
end

local function upgrade(name, moniker, icon, effect, amount, against, description)
    return
    {
        name = name,
        moniker = moniker,
        description = description,
        icon = icon,
        effect = effect,
        amount = amount,
        against = against,
    }
end

local upgrades =
{
    upgrade('Dogfighting', 'Ace', 'au_plane_dogfighting', 'attack_percent', percent_bonus, 'air', percent('attack', 'aircraft')),
    upgrade('Interception', 'Guardian', 'au_plane_interception', 'defense_percent', percent_bonus, 'air', percent('defense', 'aircraft')),
    upgrade('Siege', 'Siege', 'au_plane_siege', 'attack_percent', percent_bonus, 'city', percent('attack', 'cities')),
    upgrade('Air Targeting', 'Hunter', 'au_plane_targeting', 'attack_percent', percent_bonus, 'ship', percent('attack', 'ships')),
    upgrade('Bombardment', 'Strike', 'au_plane_bombardment', 'attack_percent', percent_bonus, 'land', percent('attack', 'land units')),
    upgrade('Range', 'Long Range', 'au_plane_range', 'movement', movement_thirds, nil, '+1 movement'),
}

local rules =
{
    { id = 'plane-rank', kind = 'naval_air_rank', classes = { 'plane' } },
}

for slot, entry in ipairs(upgrades) do
    entry.id = 'plane-' .. slot
    entry.kind = 'naval_air_upgrade'
    entry.class = 'plane'
    entry.slot = slot - 1
    rules[#rules + 1] = entry
end

return
{
    provider_id = 'aeshur.air-upgrades',
    rules = rules,
}
