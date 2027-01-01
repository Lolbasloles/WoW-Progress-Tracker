# WoWProgressTracker

Lightweight addon to export your character and account progress from **World of Warcraft (Retail)** to a plain text file (`SavedVariables`) that you can share with an AI model.

## Installation

1. Copy the entire **`WoWProgressTracker`** folder into your WoW addons directory:
   ```
   C:\Program Files (x86)\World of Warcraft\_retail_\Interface\AddOns\WoWProgressTracker
   ```
   *(Adjust the path if your game is installed on a different drive).*
2. When launching the game, make sure **WoW Progress Tracker (Export)** is enabled under **AddOns**.

## How to Use

1. Log in with each character you want to track (a few seconds is enough).
2. The addon automatically saves data on login, when opening your bank, and on logout, or you can trigger it manually by typing **`/wpt`** or **`/exportar`** in chat.
3. Run **`/reload`** (or log out / exit the game) so WoW writes the data to disk.

## Where the Data File Is Located

The generated file is saved at:
```
World of Warcraft\_retail_\WTF\Account\<YOUR_ACCOUNT>\SavedVariables\WoWProgressTracker.lua
```

## What It Tracks

- **Per character:** Level, class, race, faction, gold, rested XP, ilvl, War Mode, professions (and available Concentration), all reputations, active quests, all completed quest IDs, currencies with balance, weekly raid/dungeon lockouts, and personal bank items.
- **Account-wide:** Game version, total gold summed across scanned characters, mounts, toys, all completed achievement IDs, and Warband Bank items and gold.
