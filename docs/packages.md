# First-party package catalog

Every title release includes the thirteen packages below, disabled by default.
The title's [mods guide](https://github.com/ReRevvedRecomp/rerevved/blob/main/docs/mods.md) covers enabling them. Each
Each Lua package has a manifest and a single declaration under `mods/<id>/`.
Custom civilization packages use the same installation roots but keep their
source under `civilizations/<id>/`; see [Making mods](making-mods.md#custom-civilizations).

## Bundled packages

| Package | ID | Declared gameplay change |
|---|---|---|
| Air Upgrades | `air-upgrades` | Bombers and Fighters become Veteran and Elite by winning battles. An Elite plane chooses one of six upgrades. |
| Cataphracts Defense | `cataphracts-defense` | Roman Cataphracts gain +1 base Defense. |
| Chinese Archer Attack | `chinese-archer-attack` | The Chinese Ancient era ability becomes +1 Attack for Archers and Crossbow Archers. |
| Chinese Library Gold | `chinese-library-gold` | Chinese-owned Libraries add +1 to final city Gold, preserving native Science. |
| Crossbow Archers | `crossbow-archers` | Engineering unlocks Crossbow Archers. China's are named Chu Ko Nu. |
| Founding Militia | `founding-militia` | Each newly founded human or AI city gets an extra Militia with Loyalty. |
| Hills Production | `hills-production` | Hills gain +1 base Production for every player. Requires ReRevved 0.5.0 or newer. |
| Hoplite Loyalty | `hoplite-loyalty` | Newly created Greek Hoplites receive Loyalty; the cost rule uses -30 percentage points. |
| Jaguar Woodsman | `jaguar-woodsman` | Aztec Jaguar Warriors gain 50 percentage points of Attack and Defense when the defender's battle tile is Forest. |
| Keshik Movement | `keshik-movement` | Mongolian Keshiks gain +1 ordinary effective Movement. |
| Mongol Horseback | `mongol-horseback` | The Mongolian Ancient ability becomes Knowledge of Horseback Riding. |
| Naval Warfare | `naval-warfare` | Ships other than Galleys attack enemy cities. Archers, Riflemen, Modern Infantry, Catapults, Cannons and Artillery attack an adjacent enemy ship at half strength. Submarines gain 1 Movement and are hidden from other players. A city with a Harbor builds Veteran ships. Ships become Veteran and Elite by winning battles. An Elite ship chooses one of six upgrades. |
| Stonehenge Religion | `stonehenge-religion` | Newly completing Stonehenge grants Religion if the owner does not already have it, without replacing native Culture. |

## Editable values

Canada is the `canada` custom civilization package. Its definition describes
the Canadian cities, leader, portraits, greeting audio, and ability text;
`rules.lua` owns the gameplay rules. Edit the definition and rules together,
then build and verify the package before installing it.

Edit the local values in `mods/<id>/main.lua`, not generated output, then
[build the package](development.md#build-packages) and install it as a
[custom copy](https://github.com/ReRevvedRecomp/rerevved/blob/main/docs/mods.md#install-or-customize-a-package).

| Package | Local value or declaration | Text maintenance |
|---|---|---|
| Air Upgrades | `percent_bonus = 50`, `movement_thirds = 3` | Upgrade names, monikers and descriptions are authored in the `upgrade` calls; percent descriptions use `percent_bonus`, the others are separate text. |
| Cataphracts Defense | `defense_bonus = 1` | Nation Select text uses the same value. |
| Chinese Archer Attack | `era_unit_ability` with `ability = 'archers_plus_one_attack'` | Keep the ability selector and its text consistent. |
| Chinese Library Gold | `building_yield` with `gold_addition = 1` | No Nation Select text rule. |
| Crossbow Archers | `attack = 3`, `defense = 4`, `production = 20` | No Nation Select text rule. |
| Hills Production | `production_bonus = 1` | No Nation Select text rule. |
| Hoplite Loyalty | `production_delta = -30` | The `10 Production` text is authored separately; update and verify it after a cost edit. |
| Jaguar Woodsman | `forest_bonus = 50` | Both combat deltas and Nation Select text use this value. |
| Keshik Movement | `movement_bonus = 1` | Nation Select text uses the same value. |
| Mongol Horseback | `era_technology_ability` with `technology = 'horseback_riding'` | Keep the ability selector and its text consistent. |
| Naval Warfare | `shore_units`, `hidden_units`, `detectors`, `movement_bonus = 1`, `veteran_building = 'harbor'`, `percent_bonus = 50`, `movement_thirds = 3`, `support_bonus = 100`, `capture_chance = 50` | Upgrade names, monikers and descriptions are authored in the `upgrade` calls; percent descriptions use `percent_bonus`, the others are separate text. |
| Stonehenge Religion | `wonder_completion_technology` with `wonder = 'stonehenge'`, `technology = 'religion'` | No Nation Select text rule. |
| Founding Militia | `city_founding_unit` with `unit = 'militia'`, `upgrades = {'loyalty'}` | No Nation Select text rule. |

The title's [Lua contract](https://github.com/ReRevvedRecomp/rerevved/blob/main/docs/modding-api.md#lua-rules-contract-1)
defines numeric ranges, IDs, selectors, and rejected combinations. Package
assembly checks source and metadata, not the values returned by executing Lua.
Do not treat every syntactically valid number as a supported gameplay value.

## Save-state and testing notes

- Founding Militia grants the unit only when a city is founded, not when one is
  captured or a save is loaded.

- Hoplite's default cost is 10 ordinary undiscounted Production. The title
  applies the percentage after native discounts and before its army factor;
  the authored text is not a calculation for every production context.
- Jaguar's Forest test uses the defender's battle tile for both Attack and
  Defense, not simply the attacker's starting terrain.
- Keshik's ordinary effective-movement rule does not establish coverage of
  special movement paths, movement budgets, command costs, AI, or presentation.
- Mongol Horseback's granted technology remains ordinary saved state after
  the package is disabled. Test the starting grant in a fresh game.
- Naval Warfare publishes one rule each of `naval_city_attack`,
  `shore_ship_attack`, `unit_stealth`, `building_veteran` and
  `naval_air_rank`, and six `naval_air_upgrade` rules.
  - City attacks: the title keeps the Galley out of them.
  - Shore attacks: a listed land unit attacks an adjacent enemy ship from land
    or while carried aboard a ship, at half its attack strength after bonuses
    and with no naval support for either side; Unique Units follow their base
    unit. Combat is otherwise native, so the loser dies and a winner stays on
    its tile. `shore_units` accepts the land units that the title's Lua
    contract names.
  - Stealth: another player sees a listed unit only on a tile that player
    already sees, and only with a unit or city next to it or a `detectors`
    unit within two tiles. Every move and attack starts next to its target, so
    a unit that would enter or attack the tile sees the Submarine first. AI
    players are not affected, and the title does not establish that the unit
    marker, the tile's unit list or the minimap hide the unit.
  - Harbor: a ship completed in a city that holds `veteran_building` starts
    at Veteran rank. The Harbor's native effect is unchanged.
  - Rank and upgrades: the rank rule names the `ship` class only, so planes
    stay native unless Air Upgrades is enabled. Movement counts thirds of a
    tile, so `movement_thirds = 3` is one tile, the same as the native March
    upgrade. `support_bonus = 100` is added to a base of 100 percent, doubling
    naval support. A ship with the Privateer upgrade that attacks and defeats
    an enemy ship at sea has a `capture_chance` percent chance to gain a new
    ship of that type on its own tile.
- Air Upgrades publishes one `naval_air_rank` rule for the `plane` class and
  six `naval_air_upgrade` rules. It does not depend on Naval Warfare.
- In both upgrade packages a human player chooses between up to two upgrades
  at Elite, and the title gives an AI player's unit one upgrade it does not hold.
  Elite upgrades chosen in a save remain held by the unit but have no effect
  while the package is disabled. Each package ships its own upgrade icons:
  `icon` names a package key, and the key `<prefix>_<class>_<name>` is drawn
  by `content/upgrade_<prefix>_<class>_<name>.png`, packed as
  `upgrade_<prefix>_<class>_<name>.dds`. The prefix is `nw` in Naval Warfare
  and `au` in Air Upgrades. See
  [Content sources](making-mods.md#content-sources).
- Stonehenge does not grant Religion on load, activation, or city capture.
  Already acquired Religion is not removed when the package is disabled.
- The Crossbow Archers package ships no body or icon, so the unit looks like
  an Archer and shows the Archer's icon.
- Chinese Archer Attack works without Crossbow Archers; China's bonus then
  reaches only Archers.
- Chinese Library Gold applies to existing Libraries as well as new ones.
  Previously credited Gold is not undone by disabling the package. Signed
  amounts and overflow handling follow the title's
  [effect contracts](https://github.com/ReRevvedRecomp/rerevved/blob/main/docs/modding-api.md#v2-amounts).

Keep backups when testing. For each change, distinguish what the source
requests, what F2 accepts, and what was observed in the game.
