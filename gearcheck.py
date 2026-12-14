"""Gear Check for Path of Exile 2: start here.

Hover an item in game, press the hotkey (default F7), and a small popup tells you if equipping it
makes your build STRONGER or WEAKER, using Path of Building 2's own maths on your saved build.

This file only starts the app. The code lives in:
    app/      the window, popup, hotkey and settings (see app/__init__.py for a map)
    engine/   Path of Building 2 running inside Gear Check, and the Lua that does the comparing

start_gearcheck.bat runs this file.
"""
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # so `import app` works however this file is started

from app.main_window import GearCheckApp  # noqa: E402
from app.settings import log  # noqa: E402


def main():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on high-DPI screens
        except Exception:
            pass
        try:
            # Its own taskbar entry with Gear Check's logo, instead of Python's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GearCheck.PoE2")
        except Exception:
            pass
    try:
        GearCheckApp().run()
    except Exception:
        log(traceback.format_exc())
        raise


if __name__ == "__main__":
    main()
