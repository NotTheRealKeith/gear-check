"""Finding Path of Building 2 and your builds on this PC, so you don't have to pick them by hand.

PoB2 comes in two layouts, and both work:
    installed   everything in one folder (lua51.dll, Launch.lua, Modules/ ...)
    dev copy    a GitHub checkout: the program in src/, lua51.dll etc. in runtime/

Used by: main_window.py (at startup and for the "PoB2 folder..." / "Choose build..." buttons).
"""
import glob
import os
import sys


def documents_dirs():
    """Your Documents folder(s): the real one from Windows, plus the usual places (incl. OneDrive)."""
    home = os.path.expanduser("~")
    dirs = []
    if sys.platform == "win32":
        try:
            import ctypes.wintypes
            buf = ctypes.create_unicode_buffer(260)
            ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf)  # CSIDL_PERSONAL = Documents
            dirs.append(buf.value)
        except Exception:
            pass
    dirs += [os.path.join(home, "Documents"), os.path.join(home, "OneDrive", "Documents")]
    seen, out = set(), []
    for d in dirs:
        if d and d not in seen and os.path.isdir(d):
            seen.add(d)
            out.append(d)
    return out


def is_pob2_dir(d):
    """True if `d` is a PoB2 folder, installed or dev copy."""
    if not d:
        return False
    installed = (os.path.isfile(os.path.join(d, "lua51.dll")) and os.path.isfile(os.path.join(d, "Launch.lua"))
                 and os.path.isdir(os.path.join(d, "Modules")))
    dev_copy = (os.path.isfile(os.path.join(d, "runtime", "lua51.dll"))
                and os.path.isfile(os.path.join(d, "src", "Launch.lua")))
    return installed or dev_copy


def find_pob2_dir():
    """Look for an installed PoB2 in AppData and Program Files. None if not found."""
    env = os.environ
    roots = [env.get("APPDATA"), env.get("LOCALAPPDATA"), os.path.join(env.get("LOCALAPPDATA", ""), "Programs"),
             env.get("PROGRAMFILES"), env.get("PROGRAMFILES(X86)")]
    candidates = []
    for r in roots:
        if r and os.path.isdir(r):
            candidates += glob.glob(os.path.join(r, "Path of Building*"))
    # Prefer the PoE2 install over the PoE1 one.
    candidates.sort(key=lambda p: ("poe2" not in p.lower().replace(" ", ""), p))
    for c in candidates:
        if is_pob2_dir(c) and glob.glob(os.path.join(c, "*PoE2*.exe")):
            return c
    for c in candidates:
        if is_pob2_dir(c) and "poe2" in c.lower().replace(" ", ""):
            return c
    return None


def find_builds_dir():
    """PoB2's builds folder: the one set in PoB2's Settings.xml, else Documents/Path of Building (PoE2)/Builds."""
    for docs in documents_dirs():
        user = os.path.join(docs, "Path of Building (PoE2)")
        settings = os.path.join(user, "Settings.xml")
        if os.path.isfile(settings):
            try:
                import xml.etree.ElementTree as ET
                for node in ET.parse(settings).getroot().iter("Misc"):
                    p = node.attrib.get("buildPath")
                    if p and os.path.isdir(p):
                        return p
            except Exception:
                pass
        b = os.path.join(user, "Builds")
        if os.path.isdir(b):
            return b
    return None


def newest_build(builds_dir):
    """The most recently saved build file in that folder (or its subfolders)."""
    files = glob.glob(os.path.join(builds_dir, "**", "*.xml"), recursive=True)
    return max(files, key=os.path.getmtime) if files else None
