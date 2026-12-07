local percent_bonus = 50
local movement_thirds = 3
local support_bonus = 100

local function percent(stat, against)
    return '+' .. percent_bonus .. '% ' .. stat .. (against and ' against ' .. against or '')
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
    ship =
    {
        upgrade('Coastal Raider', 'Raider', 'nau_ship_raider', 'attack_percent', percent_bonus, 'city', percent('attack', 'cities')),
        upgrade('Targeting', 'Wolfpack', 'nau_ship_targeting', 'attack_percent', percent_bonus, 'ship', percent('attack', 'ships')),
        upgrade('Armor Plating', 'Ironclad', 'nau_ship_armor', 'defense_percent', percent_bonus, 'any', percent('defense')),
        upgrade('Flak Guns', 'Flak', 'nau_ship_flak', 'defense_percent', percent_bonus, 'air', percent('defense', 'aircraft')),
        upgrade('Mobility', 'Swift', 'nau_ship_mobility', 'movement', movement_thirds, nil, '+1 movement'),
        upgrade('Fleet Support', 'Escort', 'nau_ship_support', 'naval_support_percent', support_bonus, nil, 'Naval support doubled'),
    },
    plane =
    {
        upgrade('Dogfighting', 'Ace', 'nau_plane_dogfighting', 'attack_percent', percent_bonus, 'air', percent('attack', 'aircraft')),
        upgrade('Interception', 'Guardian', 'nau_plane_interception', 'defense_percent', percent_bonus, 'air', percent('defense', 'aircraft')),
        upgrade('Siege', 'Siege', 'nau_plane_siege', 'attack_percent', percent_bonus, 'city', percent('attack', 'cities')),
        upgrade('Air Targeting', 'Hunter', 'nau_plane_targeting', 'attack_percent', percent_bonus, 'ship', percent('attack', 'ships')),
        upgrade('Bombardment', 'Strike', 'nau_plane_bombardment', 'attack_percent', percent_bonus, 'land', percent('attack', 'land units')),
        upgrade('Range', 'Long Range', 'nau_plane_range', 'movement', movement_thirds, nil, '+1 movement'),
    },
}

local rules =
{
    { id = 'naval-air-rank', kind = 'naval_air_rank' },
}

for _, class in ipairs({ 'ship', 'plane' }) do
    for slot, entry in ipairs(upgrades[class]) do
        entry.id = class .. '-' .. slot
        entry.kind = 'naval_air_upgrade'
        entry.class = class
        entry.slot = slot - 1
        rules[#rules + 1] = entry
    end
end

return
{
    provider_id = 'aeshur.naval-air-upgrades',
    rules = rules,
}
