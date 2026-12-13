"""Gear Check's engine: Path of Building 2 running inside Gear Check (no PoB2 window).

What each file does:
    pob_engine.py              starts PoB2 through its own LuaJIT (lua51.dll) and calls the Lua below
    lua/bridge.lua             loads the Lua files below; start-up and loading a build
    lua/helpers.lua            JSON, percentages, the STRONGER / WEAKER rules
    lua/skills.lua             weapon sets, which skill measures which set, trap weapons, skill pickers
    lua/flasks.lua             the verdict for flasks and charms
    lua/compare.lua            reading an item and comparing it in every slot it fits
    lua/finished.lua           the "Finished" tab: quality, sockets, choosing runes
    lua/best_case.lua          the "Best case" tab: the best mods for the open prefix/suffix slots
    lua/gear.lua               your gear, "I equipped it", the control panel summary
    pob_headless/headless.lua  starts PoB2 without a window (adapted from PoB2's HeadlessWrapper.lua, MIT)
    pob_headless/trap_support.lua  adds trap weapons to PoB2 in memory until PoB2 supports them itself

PoB2's own files are never changed; anything Gear Check needs is patched in memory while PoB2 loads.
"""
