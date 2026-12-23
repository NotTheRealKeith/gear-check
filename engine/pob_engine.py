"""Runs Path of Building 2's calculation engine inside Python.

It loads the LuaJIT library that ships with your PoB2 install (lua51.dll on Windows) through ctypes,
starts PoB2 with no window (pob_headless/headless.lua), and calls the GC.* functions in lua/
(start at lua/bridge.lua for a map). Each method below calls one GC function and returns its JSON
answer as a Python dict.

All calls must come from the same thread (Gear Check uses Tk's main thread).

Used by: app/main_window.py and app/popup.py.
"""
import ctypes
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))  # the engine folder; the Lua side gets it as GC_DIR
# (In GearCheck.exe this is _internal/engine: gearcheck.spec bundles lua/ and pob_headless/ there.)
LUA_MULTRET = -1


class LuaError(RuntimeError):
    """A Lua error inside PoB2 or the GC functions; the message is Lua's."""


class PobEngine:
    def __init__(self, pob_dir, lua_lib=None):
        self.pob_dir = os.path.abspath(pob_dir)
        # Installed PoB2 keeps everything in one folder. A dev copy from GitHub
        # keeps the program in src/ and lua51.dll etc. in runtime/.
        if os.path.isfile(os.path.join(self.pob_dir, "src", "Launch.lua")):
            self.src_dir = os.path.join(self.pob_dir, "src")
            self.rt_dir = os.path.join(self.pob_dir, "runtime")
        else:
            self.src_dir = self.rt_dir = self.pob_dir
        if lua_lib is None:
            lua_lib = os.path.join(self.rt_dir, "lua51.dll")
        if sys.platform == "win32":
            os.add_dll_directory(self.rt_dir)
        self.lib = ctypes.CDLL(lua_lib)
        self._bind()
        self.L = self.lib.luaL_newstate()
        if not self.L:
            raise LuaError("Couldn't start Lua")
        self.lib.luaL_openlibs(self.L)

    def _bind(self):
        """Declare the Lua C functions Gear Check uses, with their argument types."""
        lib = self.lib
        lib.luaL_newstate.restype = ctypes.c_void_p
        lib.luaL_openlibs.argtypes = [ctypes.c_void_p]
        lib.luaL_loadbuffer.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p]
        lib.luaL_loadbuffer.restype = ctypes.c_int
        lib.lua_pcall.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        lib.lua_pcall.restype = ctypes.c_int
        lib.lua_tolstring.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_size_t)]
        lib.lua_tolstring.restype = ctypes.c_void_p
        lib.lua_settop.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.lua_gettop.argtypes = [ctypes.c_void_p]
        lib.lua_gettop.restype = ctypes.c_int
        lib.lua_pushlstring.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]

    def _tostring(self, idx):
        """The Lua value at stack position `idx` as a Python string."""
        n = ctypes.c_size_t()
        p = self.lib.lua_tolstring(self.L, idx, ctypes.byref(n))
        if not p:
            return None
        return ctypes.string_at(p, n.value).decode("utf-8", "replace")

    def call(self, code, *args):
        """Run a Lua chunk with string arguments (as ...) and return its first result as a string."""
        b = code.encode("utf-8")
        top = self.lib.lua_gettop(self.L)
        if self.lib.luaL_loadbuffer(self.L, b, len(b), b"=gearcheck") != 0:
            err = self._tostring(-1)
            self.lib.lua_settop(self.L, top)
            raise LuaError(err)
        for a in args:
            ab = a.encode("utf-8")
            self.lib.lua_pushlstring(self.L, ab, len(ab))
        if self.lib.lua_pcall(self.L, len(args), 1, 0) != 0:
            err = self._tostring(-1)
            self.lib.lua_settop(self.L, top)
            raise LuaError(err)
        res = self._tostring(-1)
        self.lib.lua_settop(self.L, top)
        return res

    def start(self, extra_lua_files=()):
        """Start PoB2 headless. Takes a few seconds."""
        os.chdir(self.src_dir)
        gc_dir = HERE.replace("\\", "/")
        src = self.src_dir.replace("\\", "/")
        rt = self.rt_dir.replace("\\", "/")
        ext = "dll" if sys.platform == "win32" else "so"
        self.call(
            "GC_DIR = ...\n"
            "package.path = '{src}/?.lua;{rt}/lua/?.lua;{rt}/lua/?/init.lua;' .. package.path\n"
            "package.cpath = '{rt}/?.{ext};' .. package.cpath\n".format(src=src, rt=rt, ext=ext),
            gc_dir,
        )
        for f in extra_lua_files:
            self.call("dofile(...)", f.replace("\\", "/"))
        self.call("dofile(...)", gc_dir + "/lua/bridge.lua")
        self.call("return GC.init()")

    def load_build(self, path):
        """Load a PoB2 build file. GC.loadBuild in lua/bridge.lua."""
        return json.loads(self.call("return GC.loadBuild(...)", path.replace("\\", "/")))

    def compare(self, item_text):
        """Compare a copied item with your gear in every slot it fits. GC.compare in lua/compare.lua."""
        return json.loads(self.call("return GC.compare(...)", item_text))

    def score(self, item_text, slot_name=""):
        """Quick compare for the Market list: one slot (`slot_name` if it fits, else the best), no stat lines
        (see GC.score)."""
        return json.loads(self.call("return GC.score(...)", item_text, slot_name))

    def finish(self, item_text, rune_tier="best"):
        """Compare the item as it would be with 20% quality, full sockets and the best rune
        (of `rune_tier`: lesser, normal, greater, perfect, other, or best = any). GC.finish in lua/finished.lua."""
        return json.loads(self.call("return GC.finish(...)", item_text, rune_tier))

    def best_case(self, item_text, rune_tier="best"):
        """Compare the finished item with the best mod in each open prefix/suffix slot.
        GC.bestCase in lua/best_case.lua."""
        return json.loads(self.call("return GC.bestCase(...)", item_text, rune_tier))

    def equip_last(self, slot_name):
        """Put the last compared item into a slot (in memory only). GC.equipLast in lua/gear.lua."""
        return json.loads(self.call("return GC.equipLast(...)", slot_name))

    def equip_text(self, slot_name, item_text):
        """Put a saved "I equipped it" item back into a slot. GC.equipText in lua/gear.lua."""
        return json.loads(self.call("return GC.equipText(...)", slot_name, item_text))

    def list_skills(self):
        """Skills you can pick as the main skill. GC.listSkills in lua/skills.lua."""
        return json.loads(self.call("return GC.listSkills()"))

    def set_main_skill(self, index):
        """Make socket group `index` PoB2's main skill. GC.setMainSkill in lua/skills.lua."""
        return json.loads(self.call("return GC.setMainSkill(...)", str(index)))

    def unique_ranges(self, name):
        """A unique's mod lines with roll ranges from PoB2's unique list (see GC.uniqueRanges)."""
        return json.loads(self.call("return GC.uniqueRanges(...)", name))

    def summary(self):
        """DPS, life, ES and EHP for the control panel. GC.summary in lua/gear.lua."""
        return json.loads(self.call("return GC.summary()"))

    def gear(self):
        """Every slot's item, for the inventory screen. GC.gear in lua/gear.lua."""
        return json.loads(self.call("return GC.gear()"))

    def skills_by_set(self):
        """The damage skills per weapon set, and which one is measured. GC.skillsBySet in lua/skills.lua."""
        return json.loads(self.call("return GC.skillsBySet()"))

    def set_set_skill(self, weapon_set, index):
        """Measure weapon set `weapon_set` with socket group `index` (0 = automatic). GC.setSetSkill."""
        return json.loads(self.call("return GC.setSetSkill(...)", str(weapon_set), str(index)))
