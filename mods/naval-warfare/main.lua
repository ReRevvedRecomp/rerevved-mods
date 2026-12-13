local shore_units =
{
    'archer',
    'riflemen',
    'modern_infantry',
    'catapult',
    'cannon',
    'artillery',
}

local hidden_units = { 'submarine' }
local detectors = { 'battleship' }
local movement_bonus = 1

local veteran_building = 'harbor'

local percent_bonus = 50
local movement_thirds = 3
local support_bonus = 100
local capture_chance = 50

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
    upgrade('Coastal Raider', 'Raider', 'nw_ship_raider', 'attack_percent', percent_bonus, 'city', percent('attack', 'cities')),
    upgrade('Targeting', 'Wolfpack', 'nw_ship_targeting', 'attack_percent', percent_bonus, 'ship', percent('attack', 'ships')),
    upgrade('Armor Plating', 'Ironclad', 'nw_ship_armor', 'defense_percent', percent_bonus, 'any', percent('defense')),
    upgrade('Privateer', 'Privateer', 'nw_ship_privateer', 'capture_percent', capture_chance, nil, capture_chance .. '% chance to capture a defeated ship'),
    upgrade('Mobility', 'Swift', 'nw_ship_mobility', 'movement', movement_thirds, nil, '+1 movement'),
    upgrade('Fleet Support', 'Escort', 'nw_ship_support', 'naval_support_percent', support_bonus, nil, 'Naval support doubled'),
}

local rules =
{
    { id = 'naval-city-attack', kind = 'naval_city_attack' },
    { id = 'shore-ship-attack', kind = 'shore_ship_attack', units = shore_units },
    {
        id = 'submarine-stealth',
        kind = 'unit_stealth',
        units = hidden_units,
        detectors = detectors,
        movement = movement_bonus,
    },
    { id = 'harbor-veteran', kind = 'building_veteran', building = veteran_building, class = 'ship' },
    { id = 'ship-rank',      kind = 'naval_air_rank',   classes = { 'ship' } },
}

for slot, entry in ipairs(upgrades) do
    entry.id = 'ship-' .. slot
    entry.kind = 'naval_air_upgrade'
    entry.class = 'ship'
    entry.slot = slot - 1
    rules[#rules + 1] = entry
end

return
{
    provider_id = 'aeshur.naval-warfare',
    rules = rules,
}
