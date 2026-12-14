"""Getting the hovered item's text out of the game, and handing keyboard focus back to it.

PoE2 copies the item under the mouse when you press Ctrl+C (Ctrl+Alt+C copies the "advanced" text,
which also labels prefixes and suffixes). Gear Check sends that keypress for you when you press the
hotkey: exactly one copy per hotkey press, nothing else is automated.

It also holds the Windows helpers that stop the popup from taking keyboard focus away from the game.

Used by: main_window.py (copy_hovered_item, read_clipboard) and popup.py (the focus helpers).
"""
import sys
import time
import tkinter as tk

from app import hotkey as hk
from app.settings import log


def read_clipboard(root):
    """The clipboard's text, or "" if it holds no text."""
    try:
        return root.clipboard_get()
    except tk.TclError:
        return ""


def send_copy(advanced=False):
    """Press Ctrl(+Alt)+C slowly, like a person would, so the game reliably notices it."""
    keys = ["ctrl", "alt", "c"] if advanced else ["ctrl", "c"]
    for k in keys:
        hk.keyboard.press(k)
        time.sleep(0.04)
    for k in reversed(keys):
        hk.keyboard.release(k)
        time.sleep(0.02)


def wait_for_clipboard(root, seconds):
    """Wait up to `seconds` for text to appear on the clipboard; returns it, or "" if none came."""
    t0 = time.time()
    while time.time() - t0 < seconds:
        root.update()
        text = read_clipboard(root)
        if text.strip():
            return text
        time.sleep(0.03)
    return ""


def copy_hovered_item(root, hotkey):
    """Copy the item under the mouse in game. Returns its text, or "" if nothing was copied.

    Waits until you've let go of the hotkey's keys (so the game sees a clean Ctrl+C), then tries
    up to 3 times; the last try uses Ctrl+Alt+C. Equipped items used to fail to copy without this.
    """
    t0 = time.time()
    while time.time() - t0 < 1.5 and hk.any_pressed(hk.keys_in(hotkey)):
        time.sleep(0.02)
    time.sleep(0.05)
    text = ""
    for attempt in range(3):
        root.clipboard_clear()
        root.update()
        send_copy(advanced=(attempt == 2))
        text = wait_for_clipboard(root, 0.6)
        if text.strip():
            break
    if not text.strip():
        log("copy failed after 3 attempts")
    return text


# --- keeping keyboard focus on the game (Windows only; does nothing elsewhere) ---

def foreground_window():
    """The window that has keyboard focus right now (the game, when you press the hotkey)."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        return ctypes.windll.user32.GetForegroundWindow()
    except Exception:
        return None


def restore_foreground(hwnd):
    """Give keyboard focus back to that window after the popup appears."""
    if not hwnd or sys.platform != "win32":
        return
    try:
        import ctypes
        if ctypes.windll.user32.GetForegroundWindow() != hwnd:
            ctypes.windll.user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def make_no_activate(win):
    """Stop a Tk window from ever taking keyboard focus (WS_EX_NOACTIVATE), and keep it off the taskbar."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        GWL_EXSTYLE, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW = -20, 0x08000000, 0x00000080
        style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
    except Exception:
        pass
