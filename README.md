# Gear Check for Path of Exile 2

**Hover over an item, press a key, and see straight away whether it makes your character stronger or weaker.**

Gear Check runs [Path of Building 2](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2)'s calculation engine in the background on your saved build. Press the hotkey over any item (on the ground, in your bag, stash or a vendor's shop), and a small popup shows the verdict:

| | |
|---|---|
| ![Weaker verdict](docs/popup-weaker.png) | ![Stronger verdict](docs/popup-stronger.png) |

- **Damage:** % change to the DPS of the skill you pick
- **Toughness:** % change to effective hit pool (life, ES, armour, evasion and resistances combined)
- **Warnings:** a resistance dropping, or not having enough Str, Dex or Int to use your gear
- **Every gear slot**, with the best slot picked for rings and weapons, and weapons judged on their own weapon set
- **As listed / Finished / Best case** tabs: the item as it is, with 20% quality, sockets and a rune, and with the best mods it could still roll
- An **inventory screen** in the control panel that lights up the slots the item fits
- The popup **never takes keyboard focus** from the game, and closes when you move the mouse away

> Unofficial fan tool, not affiliated with Grinding Gear Games. Like Exiled Exchange 2, each key press sends a single Ctrl+C to copy the item. Nothing else is automated.

## How it works

```
 PoE2 ──Ctrl+C──▶ clipboard ──▶ app/ (hotkey, popup) ──ctypes──▶ PoB2's lua51.dll
                                                                  │
                                                                  ▼
                                popup ◀── engine/lua/: PoB2 headless, "equip" the item
                                          in each slot it fits, compare the results
```

Gear Check uses your own PoB2 copy, so its maths updates whenever PoB2 does. PoB2's files are never changed.

### What does what

| File | What it does |
|---|---|
| `gearcheck.py` | Starts Gear Check (`start_gearcheck.bat` runs it) |
| `assets/`, `tools/make_icon.py` | The logo (`gearcheck.ico`), and the script that draws it |
| `create_shortcut.bat` | Makes the desktop / Start menu shortcut |
| **`app/`** | **The window and popup (Python)** |
| `app/main_window.py` | The control panel, and what happens when you press the hotkey |
| `app/popup.py` | The result popup: verdict, tabs, rune choice |
| `app/inventory_view.py` | The inventory screen (plain boxes, no game art) |
| `app/hotkey.py` | The global hotkey and "Change hotkey..." |
| `app/game_copy.py` | Copying the hovered item from the game, keeping focus on the game |
| `app/settings.py` | `config.ini`, `gearcheck.log` |
| `app/saved_equips.py` | `equipped.json`: items you marked "I equipped it" |
| `app/find_pob.py` | Finding PoB2 and your newest build |
| `app/wording.py`, `app/colours.py` | How numbers are written, and the colour scheme |
| **`engine/`** | **Path of Building 2 running inside Gear Check** |
| `engine/pob_engine.py` | Loads PoB2's LuaJIT through `ctypes` and calls the Lua below |
| `engine/lua/bridge.lua` | Loads the other Lua files; start-up and loading your build |
| `engine/lua/helpers.lua` | JSON, percentages, the STRONGER / WEAKER rules |
| `engine/lua/skills.lua` | Weapon sets, which skill measures which set, trap weapons |
| `engine/lua/flasks.lua` | The verdict for flasks and charms |
| `engine/lua/compare.lua` | Reading an item and comparing it in every slot it fits |
| `engine/lua/finished.lua` | The "Finished" tab: quality, sockets, runes |
| `engine/lua/best_case.lua` | The "Best case" tab: the best mods for the open slots |
| `engine/lua/gear.lua` | Your gear, "I equipped it", the panel summary |
| `engine/pob_headless/` | Starts PoB2 without a window (adapted from PoB2's `HeadlessWrapper.lua`), plus experimental trap weapon support |

Every file starts with a short note on what it does and which other files it talks to.

## Setup (Windows)

1. **Path of Building 2:** install it from the [official releases](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/releases), import your character, set your main skill and save (Ctrl+S).
   *Traps:* trap skills are currently only in PoB2's `dev` branch. Download it as a ZIP and point Gear Check at it with the **PoB2 folder...** button.
2. **Python 3.12+ (64-bit)** from python.org. Tick "Add python.exe to PATH".
3. Download this repo (Code → Download ZIP), unzip it and double-click **`install.bat`**. It also puts a **Gear Check** shortcut with the logo on your desktop and in the Start menu; start Gear Check from there (or with `start_gearcheck.bat`). Moved the folder? Run `create_shortcut.bat` again.
4. Set PoE2 to **Windowed** or **Windowed Fullscreen**, hover over an item and press **F7**.

## Using it

| Verdict | Meaning |
|---|---|
| **STRONGER** | More damage without losing toughness, or more toughness without losing damage |
| **WEAKER** | Less damage or toughness, and the other side doesn't make up for it |
| **TRADE-OFF** | You'd gain one thing and lose another. Check the numbers |
| **NO REAL CHANGE** | Less than about 1% difference either way |

- **Weapon set I / II damage:** pick which skill's damage counts on each weapon set. Weapons are judged on their own set with that set's skill, and armour, rings etc. are measured on every set.
- **Tabs:** *As listed* is the item exactly as copied. *Finished* adds 20% quality, rune sockets and the best rune (click the rune tier you actually have). *Best case* also fills the open prefix/suffix slots with the best mods it could roll. It's a ceiling, not a promise: real Exalts are random.
- **I equipped it:** tells Gear Check you're now wearing an item. It's remembered between sessions (until you save the build in PoB2 again), which is useful for gear PoB2 couldn't import.
- **Check clipboard item:** checks an item you copied yourself, e.g. from the trade site.
- **Change hotkey...:** pick another key. Keys that can't work (like Ctrl+C or a single letter) are refused.
- Gear Check reloads your build automatically when you save it in PoB2.

Settings are saved in `config.ini`, which Gear Check creates the first time it starts: the hotkey, your PoB2 folder and build, your skill picks and your rune tier. Change them from the window.

## Known limitations

- Results are only as accurate as your PoB2 build (main skill, Configuration tab and so on).
- **Trap weapons** aren't supported by PoB2 yet. Gear Check patches PoB2's item data in memory so it can score them, and marks those results as rough estimates.
- When you check a one-handed weapon against a two-hander, it compares that one weapon on its own, with no automatic off-hand.
- The popup can't appear over true fullscreen.

## Credits

All the game maths is [Path of Building Community](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2) (MIT licence). `engine/pob_headless/` contains code adapted from PoB2, and its licence is included in that folder.

## Licence

MIT. See [LICENSE](LICENSE).
