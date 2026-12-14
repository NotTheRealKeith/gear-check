"""The global hotkey (F7 by default): works while the game has focus.

Uses the `keyboard` package. Its callbacks run on a background thread, and Tk (and PoB2) may only be
used from the main thread, so this file never touches the window: it puts messages in a queue that
main_window.py reads (GearCheckApp.pump):
    "check"              the hotkey was pressed
    ("hotkey", combo)    "Change hotkey..." finished; combo is what you pressed (None on error)

Used by: main_window.py (and game_copy.py, to wait until the hotkey's keys are let go).
"""
import threading
import traceback

from app.settings import log

try:
    import keyboard  # pip install keyboard
except ImportError:
    keyboard = None

MODIFIER_KEYS = {"ctrl", "shift", "alt", "alt gr", "windows", "left ctrl", "right ctrl", "left shift",
                 "right shift", "left alt", "right alt", "left windows", "right windows"}
TYPING_KEYS = {"space", "enter", "tab", "backspace", "delete", "up", "down", "left", "right"}
MISSING = "The 'keyboard' package is missing. Run: pip install keyboard"


class Hotkey:
    def __init__(self, events):
        self.events = events      # queue.Queue shared with the main window
        self.handle = None        # the registered hotkey, if any
        self.capturing = False    # True while "Change hotkey..." waits for you to press keys

    @staticmethod
    def available():
        return keyboard is not None

    def register(self, combo):
        """Listen for `combo` (e.g. "f7" or "ctrl+f7"); replaces any earlier hotkey. Raises if it can't."""
        self.unregister()
        self.handle = keyboard.add_hotkey(combo, lambda: self.events.put("check"), suppress=False)

    def unregister(self):
        if self.handle is not None:
            try:
                keyboard.remove_hotkey(self.handle)
            except Exception:
                log(traceback.format_exc())
            self.handle = None

    def capture_new(self):
        """Wait (on a background thread) for the next key combo you press; it arrives as ("hotkey", combo)."""
        self.capturing = True
        self.unregister()  # so pressing the old key now doesn't start a check

        def wait_for_keys():
            try:
                combo = keyboard.read_hotkey(suppress=False)
            except Exception:
                log(traceback.format_exc())
                combo = None
            self.events.put(("hotkey", combo))

        threading.Thread(target=wait_for_keys, daemon=True).start()


def keys_in(combo):
    """The separate keys of a combo: "ctrl+f7" -> ["ctrl", "f7"]."""
    return [k.strip() for k in combo.replace("+", " ").split() if k.strip()]


def any_pressed(keys):
    """True while any of these keys is held down (False if that can't be checked)."""
    try:
        return any(keyboard.is_pressed(k) for k in keys)
    except Exception:
        return False


def hotkey_problem(combo):
    """Why a combo from keyboard.read_hotkey() can't be the hotkey, "cancel" for Esc, or None if it's fine."""
    parts = [p.strip() for p in combo.split("+") if p.strip()]
    if not parts:
        return "No key was pressed."
    if "esc" in parts:
        return "cancel"
    mods = [p for p in parts if p in MODIFIER_KEYS]
    keys = [p for p in parts if p not in MODIFIER_KEYS]
    if not keys:
        return "Ctrl, Shift or Alt on its own can't be the hotkey. Hold it and press another key too."
    if any("windows" in m for m in mods) or (any("alt" in m for m in mods) and ({"tab", "f4"} & set(keys))):
        return f"{combo.upper()} is used by Windows, so it can't be the hotkey."
    if any("ctrl" in m for m in mods) and "c" in keys:
        return "Gear Check presses Ctrl+C itself, so that can't be the hotkey."
    if not mods and len(keys) == 1 and (len(keys[0]) == 1 or keys[0] in TYPING_KEYS):
        return (f"{keys[0].upper()} on its own would go off while you type in chat. "
                "Use an F-key, or hold Ctrl, Shift or Alt with it.")
    return None
