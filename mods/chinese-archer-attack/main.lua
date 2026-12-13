return
{
    provider_id = 'aeshur.chinese-archer-attack',
    rules =
    {
        {
            id = 'chinese-ancient-archer-attack',
            kind = 'era_unit_ability',
            civilization = 'chinese',
            unlock_era = 'ancient',
            ability = 'archers_plus_one_attack',
        },
        {
            id = 'chinese-ancient-archer-attack-text',
            kind = 'nation_select_text',
            surface = 'era_ability',
            civilization = 'chinese',
            unlock_era = 'ancient',
            ability = 'archers_plus_one_attack',
            text = 'Archers and Crossbow Archers +1 Attack',
        },
    },
}
