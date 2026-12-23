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
| `gearcheck.spec`, `.github/workflows/release.yml` | How `GearCheck.exe` is built, and GitHub building it for each Release |
| **`app/`** | **The window and popup (Python)** |
| `app/main_window.py` | The control panel, and what happens when you press the hotkey |
| `app/popup.py` | The result popup: verdict, tabs, rune choice |
| `app/inventory_view.py` | The inventory screen (plain boxes, no game art) |
| `app/hotkey.py` | The global hotkey and "Change hotkey..." |
| `app/game_copy.py` | Copying the hovered item from the game, keeping focus on the game |
| `app/settings.py` | `config.ini`, `gearcheck.log` |
| `app/saved_equips.py` | `equipped.json`: items you marked "I equipped it" |
| `app/find_pob.py` | Finding PoB2 and your newest build |
| `app/market.py`, `app/market_view.py` | "Find on trade": similar listings scored on your build, and the Market window |
| `app/pricing.py`, `app/price_query.py`, `app/price_view.py` | "Price it": what an item would sell for, the search for comparable items, and the Price window |
| `app/trade_api.py`, `app/trade_query.py`, `app/trade_listing.py` | Talking to the trade site (rate limits), turning an item into a search, and a listing back into an item |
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
| `tests/` | Tests for "Find on trade" and "Price it" (`python -m unittest discover tests`), with saved trade answers |
| `engine/pob_headless/` | Starts PoB2 without a window (adapted from PoB2's `HeadlessWrapper.lua`), plus experimental trap weapon support |

Every file starts with a short note on what it does and which other files it talks to.

## Install (no Python needed)

You only need **Path of Building 2** and the Gear Check zip. Everything Gear Check uses stays in its own folder.

1. **Install Path of Building 2** from its [official releases](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/releases) and open it.
   - Click **Import/Export Build**, import your character, then pick your main skill and **save** (Ctrl+S).
   - In PoB2's **Configuration** tab, tick the campaign **quest rewards** you've done and set **Elemental Resistance penalty** to the act you're in. Otherwise your life, spirit and resistances won't match the game.
   - Whenever your gear or passives change in game, import again and save. Gear Check picks up the new save by itself.
2. **Download Gear Check:** on this GitHub page, click **Releases** (right-hand side), open the newest one, and under **Assets** download `GearCheck-vX.Y.zip`.
3. **Unzip it** wherever you like (for example your Documents folder). You get a `GearCheck` folder.
4. **Double-click `GearCheck.exe`** in that folder. It finds Path of Building 2 and your newest saved build by itself.
   - If Windows says **"Windows protected your PC"**: click **More info**, then **Run anyway**. This shows for any program that isn't paid-for "signed"; it only appears the first time.
   - If your antivirus complains, see *Antivirus* below.
   - Want it on your taskbar? Right-click it while it's running and choose **Pin to taskbar**.
5. In PoE2, use **Windowed** or **Windowed Fullscreen**, hover over an item and press **F7**. In the **Market**, click a listing's **Copy item** button instead.

**Updating:** download the new zip, close Gear Check, and replace the old `GearCheck` folder with the new one, but copy your old `config.ini` and `equipped.json` into the new folder first (they hold your settings and the gear you marked as equipped).

**Uninstalling:** close Gear Check and delete the `GearCheck` folder. That's all: it doesn't write anything anywhere else (no registry, no AppData, no shortcuts).

**Antivirus:** Gear Check listens for your hotkey (F7) everywhere and presses Ctrl+C for you when you press it, which is also what some bad programs do, so an antivirus may flag it even though it isn't harmful. If that happens, allow `GearCheck.exe` in your antivirus, or ask whoever shared it with you.

**Traps:** trap skills and trap weapons are only in PoB2's `dev` version for now. With the normal PoB2 release, a trap build shows "no damage skill". To use the dev version, download it as a ZIP from PoB2's GitHub and point Gear Check at it with the **PoB2 folder...** button.

### Running from source (for developers)

1. Install Path of Building 2 as above, and **Python 3.12+ (64-bit)** from python.org (tick "Add python.exe to PATH").
2. Download this repo (Code → Download ZIP), unzip it and double-click **`install.bat`**. It also puts a **Gear Check** shortcut with the logo on your desktop and in the Start menu; start Gear Check from there (or with `start_gearcheck.bat`). Moved the folder? Run `create_shortcut.bat` again.
3. Set PoE2 to **Windowed** or **Windowed Fullscreen**, hover over an item and press **F7**.

### Making a release (building the exe)

GitHub builds `GearCheck.exe` for you whenever you publish a Release (`.github/workflows/release.yml`, recipe in `gearcheck.spec`). Nothing is built on normal pushes.

1. Merge the code you want to share into `main` (the release is built from the code it points at).
2. On the repo's GitHub page, click **Releases** (right-hand side), then **Draft a new release**.
3. Click **Choose a tag**, type a new version such as `v1.1`, and click **Create new tag: v1.1 on publish**. Leave **Target** on `main`.
4. Give it a title (e.g. "Gear Check v1.1") and a few lines on what's new.
5. Click **Publish release**.
6. Open the **Actions** tab: "Build GearCheck.exe for a release" runs for about 3-5 minutes. When it has a green tick, `GearCheck-v1.1.zip` appears under the release's **Assets**. A red cross means the build failed: click it to see why; fix, then delete the release and its tag and publish again.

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

### Find on trade

Click **Find on trade** on the popup of any armour, jewellery or weapon. Gear Check looks for *instant buyout* listings like it on the PoE2 trade site and scores each one on your build, the same way as the popup.

- **What it searches for:** the same kind of item, cheapest first, with the mods that matter for *your* build at 80% or more of your item's rolls. Gear Check asks Path of Building which mods matter, so stun threshold on boots won't narrow the search if your build doesn't care about it. Life, resistances and attributes are searched as totals. Weapons are searched by physical / elemental DPS, armour by its armour / evasion / energy shield.
- **What you see:** the ten cheapest, with price (converted to divines using poe.ninja's rates), damage and toughness change, life, **damage % per divine**, and warnings ("Dex 123/126" means you'd be short of Dexterity, and a resistance that would fall under the cap). The best value is highlighted. Click a row to see its mods and your resistances with it.
- **Buying:** click **Open on trade site** and buy it yourself. The trade site has no link to a single listing, so it opens the same search in the same order: look for the same #. Gear Check never buys, whispers or presses anything in the game.
- **Settings** (in `config.ini`): `market_min_pct` (default 80: how close to your item's rolls), `market_mods` (default 4: most mods in one search), `league` (empty: the current trade league).

**Rate limits.** The trade site only lets each internet connection search a few times a minute, and blocks you for a while if you go over. Gear Check only searches when you click, one search at a time, at least 6 seconds apart, and it follows the limits the trade site sends back. If you're close to a limit it waits a few seconds (the window says so). If the site says "slow down", Gear Check tells you how long to wait and sends nothing until then. It never retries in a loop. Other trade tools on the same connection count towards the same limits. No login is needed or used. Gear Check identifies itself to the trade site as `GearCheck/<version>`.

Note: the trade site's search isn't an official GGG API. It's what the website itself uses, and many community trade tools use it the same way, but GGG hasn't approved Gear Check.

Gear Check keeps the trade site's mod list and the currency rates in a `cache` folder next to `config.ini` (safe to delete).

### Price it

Click **Price it** on the popup of anything you copy (gear, jewels, flasks, charms, uniques, gems, runes, currency) to see what you could sell it for. This is market value, not how good it is for your build, so Path of Building isn't involved.

- **Stackables** (currency, runes, omens, essences, soul cores, uncut gems …): the going rate per item on the currency exchange, plus what your whole stack is worth.
- **Uniques:** the same unique, with the 1–3 rolls that vary most at 90% or more of yours.
- **Rares and magic items:** the "key mods" buyers search for: high-tier mods (T1–T3, from the Advanced copy) of valuable kinds (+levels, damage, speed, crit, life, energy shield, resistances, movement speed, rarity, spirit, attributes on jewellery). Life, resistances and attributes are searched as totals. Weapons also use physical / elemental DPS. Rune sockets and corrupted / fractured / sanctified / mirrored must match. Normal and magic crafting bases also match the base, item level and quality.
- If fewer than 5 are found, the search is loosened step by step (first the weakest key mod goes, then the minimums drop to 75%), and the window says what was loosened. If there's still nothing, it says so instead of guessing.

**What you see:** a **start here** price and a **quick sale** price (in divines, or exalts for cheap items, rounded to normal trade numbers), a **confidence** (High / Medium / Low, from how many were found and how close their prices are), the 5 closest comparable listings with when they were listed and their key mods, and exactly what was searched for. "Start here" is around the 2nd–4th cheapest; "quick sale" is a little under the cheapest believable one. A single listing far below the rest is ignored (usually a typo or bait), and listings that have sat for days count a little lower (they're probably overpriced). These are asking prices, not sold prices.

You list the item yourself: Gear Check never lists, buys or whispers. Same rate-limit rules as Find on trade (searches and the currency exchange each have their own limits).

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
