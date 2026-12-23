"""Where Gear Check keeps its files, the log, and config.ini.

Your files sit next to gearcheck.py, or next to GearCheck.exe in the shared exe (all personal, gitignored):
    config.ini      your settings (see Settings below)
    equipped.json   items you marked "I equipped it" (see saved_equips.py)
    gearcheck.log   errors, for fixing problems. The window never shows stack traces.
    cache/          the trade site's mod and currency lists, for the Market list (safe to delete)
Gear Check writes nowhere else, so deleting its folder removes it completely.

Files that ship with Gear Check (the logo; the engine finds its own Lua files) come from BUNDLE: the gear-check
folder when run from source, or the exe's _internal folder (PyInstaller's sys._MEIPASS) in the exe.

Used by: nearly every other file in app/.
"""
import configparser
import os
import sys
import time

FROZEN = getattr(sys, "frozen", False)   # True inside GearCheck.exe (built by PyInstaller, gearcheck.spec)
if FROZEN:
    ROOT = os.path.dirname(os.path.abspath(sys.executable))   # the folder GearCheck.exe is in
    BUNDLE = getattr(sys, "_MEIPASS", ROOT)
else:
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the gear-check folder
    BUNDLE = ROOT
CONFIG_PATH = os.path.join(ROOT, "config.ini")
ICON_PATH = os.path.join(BUNDLE, "assets", "gearcheck.ico")  # the logo (tools/make_icon.py draws it)
LOG_PATH = os.path.join(ROOT, "gearcheck.log")
EQUIPS_PATH = os.path.join(ROOT, "equipped.json")
CACHE_DIR = os.path.join(ROOT, "cache")

VERSION = "1.1"   # shown to the trade site (app/trade_api.py); bump with each Release tag

DEFAULT_HOTKEY = "f7"


def log(msg):
    """Add a line to gearcheck.log (errors and odd events; never shown in the window)."""
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")


class Settings:
    """config.ini, section [gearcheck]. Keys:

        hotkey              the key that checks the hovered item (default f7)
        pob_dir             your Path of Building 2 folder
        build_file          the build you last loaded
        rune_tier           the rune tier you said you have (lesser / normal / greater / perfect / other)
        auto_check          "off" stops checking items as soon as you copy them (on by default)
        league              trade league for "Find on trade" (empty: the current softcore league)
        market_min_pct      search for mods at least this % of the item's rolls (default 80)
        market_mods         at most this many mods in a search (default 4)
        skill_<build>       the skill picked for the main weapon set of that build
        skill<N>_<build>    the skill picked for weapon set N of that build

    Changes are kept in memory until save() is called.
    """

    def __init__(self, path=CONFIG_PATH):
        self.path = path
        self.cfg = configparser.ConfigParser()
        self.cfg.read(path)
        if "gearcheck" not in self.cfg:
            self.cfg["gearcheck"] = {}
        self.values = self.cfg["gearcheck"]
        if not self.values.get("hotkey"):
            self.values["hotkey"] = DEFAULT_HOTKEY

    def get(self, key, default=""):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            self.cfg.write(f)
