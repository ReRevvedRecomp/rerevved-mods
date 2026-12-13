local attack = 3
local defense = 4
local production = 20

return
{
    provider_id = 'aeshur.crossbow-archers',
    rules =
    {
        {
            id = 'crossbow-archer',
            kind = 'crossbow_archer_unit',
            attack = attack,
            defense = defense,
            production = production,
        },
    },
}
