"""Noticing when you copy an item, so Gear Check can check it without the hotkey.

PoE2's Market can't copy an item with Ctrl+C, but each listing has a "Copy item" button. When you click it
(or press Ctrl+C on an item yourself, or use Copy on the trade website), the item's text lands on the
clipboard, and Gear Check checks it straight away. Nothing is sent to the game: this only looks at the
clipboard.

How it notices: Windows counts every clipboard change (GetClipboardSequenceNumber). Gear Check looks at that
number a few times a second, which is cheap, and only reads the clipboard when the number moves.

Used by: main_window.py (GearCheckApp: watch_clipboard, check_text).
"""
import sys


def _sequence_number():
    """Windows' count of clipboard changes, or None where that isn't available."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        return ctypes.windll.user32.GetClipboardSequenceNumber()
    except Exception:
        return None


def looks_like_item(text):
    """True for item text copied from PoE2 (in game, from the Market or the trade website)."""
    start = text.lstrip()[:200]
    return start.startswith("Item Class:") or start.startswith("Rarity:")


class ClipboardWatcher:
    """changed() is True once each time something new is copied."""

    def __init__(self):
        self.seen = _sequence_number()

    def available(self):
        return self.seen is not None

    def changed(self):
        now = _sequence_number()
        if now is None or now == self.seen:
            return False
        self.seen = now
        return True

    def ignore_current(self):
        """Treat what's on the clipboard now as already seen (e.g. Gear Check's own hotkey copy)."""
        self.seen = _sequence_number()
