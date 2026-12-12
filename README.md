# Gear Check for Path of Exile 2

**Hover over an item, press a key, and see straight away whether it makes your character stronger or weaker.**

Gear Check runs [Path of Building 2](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2)'s calculation engine in the background on your saved build. Press the hotkey over any item (on the ground, in your bag, stash or a vendor's shop), and a small popup shows the verdict:

| | |
|---|---|
| ![Weaker verdict](docs/popup-weaker.png) | ![Stronger verdict](docs/popup-stronger.png) |

- **Damage:** % change to the DPS of the skill you pick
- **Toughness:** % change to effective hit pool (life, ES, armour, evasion and resistances combined)
- **Warnings:** a resistance dropping, or not having enough Str, Dex or Int to use your gear
- **Every gear slot**, with the best slot picked for rings and weapons
- The popup **never takes keyboard focus** from the game, and closes when you move the mouse away

> Unofficial fan tool, not affiliated with Grinding Gear Games. Like Exiled Exchange 2, each key press sends a single Ctrl+C to copy the item. Nothing else is automated.

## How it works

```
 PoE2 ──Ctrl+C──▶ clipboard ──▶ gearcheck.py ──ctypes──▶ PoB2's lua51.dll
                                  (hotkey, popup)          │
                                                           ▼
                                  popup ◀── bridge.lua: PoB2 headless,
                                            "equip" the item in each valid slot,
                                            diff the outputs
```

- **`gearcheck.py`**: Tk control panel, global hotkey (`keyboard`), clipboard and the non-activating popup.
- **`pob_engine.py`**: loads the LuaJIT runtime that ships with your PoB2 install through `ctypes` and calls into Lua. Gear Check uses your own PoB2 copy, so its maths updates whenever PoB2 does.
- **`bridge.lua`**: starts PoB2 headless, loads your build, and uses PoB2's own `GetMiscCalculator` and stat-compare code to score the item in each slot it fits.
- **`pob_headless/`**: start-up code adapted from PoB2's `HeadlessWrapper.lua`, plus experimental trap weapon support.

## Setup (Windows)

1. **Path of Building 2:** install it from the [official releases](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/releases), import your character, set your main skill and save (Ctrl+S).
   *Traps:* trap skills are currently only in PoB2's `dev` branch. Download it as a ZIP and point Gear Check at it with the **PoB2 folder...** button.
2. **Python 3.12+ (64-bit)** from python.org. Tick "Add python.exe to PATH".
3. Download this repo (Code → Download ZIP), unzip it, double-click **`install.bat`** and then **`start_gearcheck.bat`**.
4. Set PoE2 to **Windowed** or **Windowed Fullscreen**, hover over an item and press **F7**.

## Using it

| Verdict | Meaning |
|---|---|
| **STRONGER** | More damage without losing toughness, or more toughness without losing damage |
| **WEAKER** | Less damage or toughness, and the other side doesn't make up for it |
| **TRADE-OFF** | You'd gain one thing and lose another. Check the numbers |
| **NO REAL CHANGE** | Less than about 1% difference either way |

- **Compare damage for:** pick which skill's damage counts. Weapons are compared in the weapon set that skill uses (e.g. pick your trap for trap weapons, or Dagger Stab for daggers).
- **I equipped it:** tells Gear Check you're now wearing an item. It's remembered between sessions, which is useful for gear PoB2 couldn't import.
- **Check clipboard item:** checks an item you copied yourself, e.g. from the trade site.
- Gear Check reloads your build automatically when you save it in PoB2.

Settings are in `config.ini` (created from `config.example.ini`): `hotkey`, `pob_dir` and `build_file`.

## Known limitations

- Results are only as accurate as your PoB2 build (main skill, Configuration tab and so on).
- **Trap weapons** aren't supported by PoB2 yet. Gear Check patches PoB2's item data in memory so it can score them, and marks those results as rough estimates.
- When you check a one-handed weapon against a two-hander, it compares that one weapon on its own, with no automatic off-hand.
- The popup can't appear over true fullscreen.

## Credits

All the game maths is [Path of Building Community](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2) (MIT licence). `pob_headless/` contains code adapted from PoB2, and its licence is included in that folder.

## Licence

MIT. See [LICENSE](LICENSE).
