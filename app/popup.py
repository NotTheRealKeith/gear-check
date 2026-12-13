"""The result popup that appears next to the mouse after a check.

What it shows, top to bottom:
    item name, then tabs (gear only; flasks and charms get no tabs):
        As listed   the item exactly as copied                      (engine compare)
        Finished    with 20% quality, rune sockets and a rune        (engine finish)
        Best case   Finished plus the best mods it could still roll  (engine best_case)
    a coloured banner saying what Finished / Best case assume, with the rune chips
    the verdict (STRONGER / WEAKER ...), your damage per weapon set, your toughness, warnings
    the stat changes, other slots it could go in, and the "I equipped it" / "Close" buttons

Finished and Best case take about a second, so they're only worked out when you click their tab,
then kept for that check (tab_results).

The popup never takes keyboard focus from the game (game_copy.make_no_activate), closes when the
mouse moves about 260 px away or after 20 s without a click, and its buttons are labels (see
popup_button for why).

Talks to: main_window.py (GearCheckApp: engine, settings, equipped_it, mark_inventory).
"""
import time
import tkinter as tk
import traceback

from app.colours import BG, BG2, FG, GREEN, RED, YELLOW, GREY, DIVIDER, FAINT, TAB_LOOK, verdict_colour
from app.game_copy import foreground_window, restore_foreground, make_no_activate
from app.settings import log
from app.wording import (TAB_NAMES, RUNE_TIER_NAMES, slot_name, damage_line, tough_text, pct_or_none,
                         signed_pct, pct_colour)

CLOSE_DISTANCE = 260   # px the mouse may move away before the popup closes
CLOSE_AFTER = 20       # seconds without a click before the popup closes
WRAP = 380             # text width in px


def popup_button(parent, text, command, padx=8, pady=2):
    """A clickable label for the popup. Not a tk.Button: on Windows those are native controls, and when two
    popups are created before the first is drawn (F7 pressed twice quickly) the new popup's buttons can fire
    by themselves, which once meant a phantom "I equipped it". A label only reacts to a real mouse click."""
    b = tk.Label(parent, text=text, bg=BG2, fg=FG, padx=padx, pady=pady, cursor="hand2", font=("Segoe UI", 9))
    # The handler must take the click event `e`. Tk sometimes calls a stale callback with no arguments
    # (seen in testing); without an event this fails harmlessly instead of acting like a click.
    b.bind("<Button-1>", lambda e: command())
    return b


def same_slot(result, slot):
    """The result for `slot` from another tab's check, if that tab has been worked out."""
    if not result or not result.get("ok"):
        return None
    return next((o for o in result["results"] if o["slotName"] == slot), None)


class ResultPopup:
    """One popup at a time: show() replaces any open one."""

    def __init__(self, app):
        self.app = app              # GearCheckApp
        self.window = None          # the Tk Toplevel while open
        self.game_window = None     # the window that had focus when it opened (the game)
        self.tab_buttons = {}       # tab key -> its label button
        self.body = None            # frame holding the current tab's contents
        self.tab_results = {}       # tab key -> engine result, for the item being shown
        self.checked_text = ""      # the item text being shown
        self.current_tab = "listed"
        self.pos = (0, 0)           # top-left where it first opened
        self.opened = 0             # time it opened or a tab was last clicked
        self.last_slot = None       # best slot of the shown item, for "I equipped it"

    # --- opening and closing ---

    def is_open(self):
        return self.window is not None

    def close(self, *_):
        if self.window is not None:
            try:
                self.window.destroy()
            except tk.TclError:
                pass
            self.window = None

    def show(self, r, item_text=""):
        """Open the popup for an engine result `r` (from compare). `item_text` is needed for the other tabs."""
        self.close()
        self.checked_text = item_text
        self.tab_results = {"listed": r}
        self.game_window = foreground_window()
        p = tk.Toplevel(self.app.root)
        self.window = p
        p.overrideredirect(True)           # no title bar
        p.attributes("-topmost", True)
        try:
            p.attributes("-alpha", 0.95)
        except tk.TclError:
            pass
        p.configure(bg=BG, highlightthickness=2, highlightbackground="#3a404b")
        f = tk.Frame(p, bg=BG, padx=14, pady=10)
        f.pack()

        # Item name and tabs.
        self.tab_buttons = {}
        if r.get("ok"):
            tk.Label(f, text=r["item"], font=("Segoe UI", 10), bg=BG, fg=GREY).pack(anchor="w")
            if r["results"][0].get("kind") not in ("flask", "charm"):
                bar = tk.Frame(f, bg=BG)
                bar.pack(anchor="w", pady=(4, 2))
                for key, name in TAB_NAMES.items():
                    b = popup_button(bar, name, lambda k=key: self.select_tab(k), padx=10, pady=1)
                    b.pack(side="left", padx=(0, 4))
                    self.tab_buttons[key] = b
        self.body = tk.Frame(f, bg=BG)
        self.body.pack(anchor="w", fill="x")

        # Buttons.
        if r.get("ok"):
            row = tk.Frame(f, bg=BG)
            row.pack(anchor="w", pady=(8, 0))
            best = r["results"][0]
            self.last_slot = best["slotName"]
            # Always the item as listed: that's the one you actually picked up.
            popup_button(row, f"I equipped it ({slot_name(best)})", self.app.equipped_it).pack(side="left",
                                                                                               padx=(0, 6))
            popup_button(row, "Close", self.close).pack(side="left")
        tk.Label(f, text="Closes when you move the mouse away", font=("Segoe UI", 8), bg=BG,
                 fg=FAINT).pack(anchor="w", pady=(6, 0))

        self.current_tab = "listed"
        self.render_tab(r, "listed")
        p.update_idletasks()
        self.pos = (p.winfo_pointerx() + 24, p.winfo_pointery() - 40)
        self.place()
        make_no_activate(p)
        restore_foreground(self.game_window)
        p.after(50, lambda: restore_foreground(self.game_window))
        self.opened = time.time()
        p.after(1000, lambda: self._auto_close(p))
        p.after(300, lambda: self._watch_mouse(p))

    def place(self):
        """Keep the popup's top-left where it first opened, but on screen whatever its new size."""
        p = self.window
        p.update_idletasks()
        x, y = self.pos
        sw, sh = p.winfo_screenwidth(), p.winfo_screenheight()
        x = min(max(0, x), sw - p.winfo_reqwidth() - 8)
        y = min(max(0, y), sh - p.winfo_reqheight() - 8)
        p.geometry(f"+{x}+{y}")

    def _auto_close(self, p):
        """Close CLOSE_AFTER seconds after the popup opened or a tab was last clicked."""
        if self.window is not p:
            return
        if time.time() - self.opened >= CLOSE_AFTER:
            self.close()
        else:
            p.after(1000, lambda: self._auto_close(p))

    def _watch_mouse(self, p):
        """Close the popup once the mouse moves well away from it (it never takes focus from the game)."""
        if self.window is not p:
            return
        try:
            mx, my = p.winfo_pointerx(), p.winfo_pointery()
            x, y, w, h = p.winfo_rootx(), p.winfo_rooty(), p.winfo_width(), p.winfo_height()
        except tk.TclError:
            return
        dx = max(x - mx, 0, mx - (x + w))
        dy = max(y - my, 0, my - (y + h))
        if (dx * dx + dy * dy) ** 0.5 > CLOSE_DISTANCE and time.time() - self.opened > 0.8:
            self.close()
            return
        p.after(120, lambda: self._watch_mouse(p))

    # --- tabs ---

    def select_tab(self, tab):
        """You clicked a tab: show it, working it out first if this is its first time."""
        p = self.window
        if p is None:
            return
        self.opened = time.time()
        if tab == self.current_tab:
            return
        self.current_tab = tab
        if tab in self.tab_results:
            self._show_tab(tab)
            return
        # Finished / Best case take about a second, so say so before working it out.
        self.render_tab(None, tab)
        self.place()
        p.update()
        p.after(20, lambda: self._work_out_tab(p, tab))

    def _work_out_tab(self, p, tab):
        if self.window is not p:
            return
        try:
            engine, tier = self.app.engine, self.app.settings.get("rune_tier", "best")
            if tab == "finished":
                r = engine.finish(self.checked_text, tier)
            else:
                r = engine.best_case(self.checked_text, tier)
        except Exception as e:
            log(traceback.format_exc())
            r = {"ok": False, "error": f"Something went wrong: {e}"}
        self.tab_results[tab] = r
        if self.window is p and self.current_tab == tab:
            self._show_tab(tab)

    def _show_tab(self, tab):
        r = self.tab_results[tab]
        self.render_tab(r, tab)
        self.place()
        restore_foreground(self.game_window)
        self.app.mark_inventory(r, tab)

    def set_rune_tier(self, tier):
        """You clicked the rune you have: remember it, and work Finished / Best case out again with it."""
        if self.window is None or tier == self.app.settings.get("rune_tier"):
            return
        self.app.settings.set("rune_tier", tier)
        self.app.settings.save()
        for t in ("finished", "best"):
            self.tab_results.pop(t, None)
        tab, self.current_tab = self.current_tab, None
        self.select_tab(tab)

    # --- drawing a tab ---

    def render_tab(self, r, tab):
        """Fill the popup body for one tab. r=None means it's still being worked out."""
        look = TAB_LOOK[tab]
        for key, b in self.tab_buttons.items():
            on = key == tab
            b.configure(bg=TAB_LOOK[key]["tab"] if on else BG2, fg="#ffffff" if on else TAB_LOOK[key]["text"],
                        font=("Segoe UI", 9, "bold" if on else "normal"))
        if self.window is not None and self.tab_buttons:
            self.window.configure(highlightbackground=look["tab"])
        body = self.body
        for w in body.winfo_children():
            w.destroy()

        def label(text, size=10, colour=FG, bold=False, pady=0, parent=None, bg=BG):
            tk.Label(parent or body, text=text, font=("Segoe UI", size, "bold" if bold else "normal"), bg=bg,
                     fg=colour, justify="left", wraplength=WRAP).pack(anchor="w", pady=pady)

        if tab != "listed":
            self._render_banner(r, tab, label)
        if r is None:
            label("Working it out…", 11, GREY, pady=(10, 10))
            return
        if not r.get("ok"):
            if tab == "listed":
                label(r.get("item") or "Gear Check", 11, FG, True)
            label(r.get("error", "Couldn't check that item."), 10, YELLOW, pady=(4, 0))
            return

        # Verdict for the best slot, and what it does to your damage and toughness.
        best = r["results"][0]
        label(best["verdict"], 22, verdict_colour(best["verdict"]), True)
        label(f"in {slot_name(best)}  (replacing {best['replacing']})", 9, GREY, pady=(0, 6))
        if best.get("kind") not in ("flask", "charm"):
            label("Your damage:", 10, GREY)
            for o in [best] + best.get("otherSets", []):
                label("   " + damage_line(o), 11, pct_colour(o["dpsPct"], 1))
            label(f"Your toughness: {tough_text(best)}   (effective hit pool)", 11, pct_colour(best["ehpPct"], 3))
            if tab != "listed":
                # What the earlier tabs said for the same slot, to show what crafting adds.
                for earlier in ("listed", "finished") if tab == "best" else ("listed",):
                    o = same_slot(self.tab_results.get(earlier), best["slotName"])
                    if o:
                        label(f"{TAB_NAMES[earlier]} it was: damage {pct_or_none(o['dpsPct'])}, "
                              f"toughness {tough_text(o)}", 9, GREY)
        extras = []
        if abs(best["lifeDiff"]) >= 1:
            extras.append(f"Life {best['lifeDiff']:+.0f}")
        if abs(best["esDiff"]) >= 1:
            extras.append(f"Energy Shield {best['esDiff']:+.0f}")
        if abs(best.get("moveDiff", 0)) >= 0.1:
            extras.append(f"Movement speed {best['moveDiff']:+.0f}%")
        if abs(best.get("rarityDiff", 0)) >= 1:
            extras.append(f"Item rarity {best['rarityDiff']:+.0f}%")
        if extras:
            label("   ".join(extras), 10, FG)
        for prob in best["problems"]:
            label("⚠ " + prob, 10, YELLOW)
        if best.get("note"):
            label("ⓘ " + best["note"], 9, GREY)
        if tab == "finished":
            label("Compared with your gear as it is now (which may not be finished either).", 8, GREY, pady=(2, 0))
        elif tab == "best":
            self._render_best_notes(r, label)

        # PoB2's stat changes (fewer on the crafted tabs, to keep the popup short).
        details = best["changes"][:8 if tab == "listed" else 5]
        if details:
            tk.Frame(body, bg=DIVIDER, height=1).pack(fill="x", pady=6)
            for c in details:
                if c.get("neutral"):
                    label("• " + c["text"], 9, GREY)
                else:
                    label(("▲ " if c.get("good") else "▼ ") + c["text"], 9, GREEN if c.get("good") else RED)
        # Other slots the item fits.
        if len(r["results"]) > 1:
            tk.Frame(body, bg=DIVIDER, height=1).pack(fill="x", pady=6)
            for o in r["results"][1:3]:
                dmg = "" if o.get("kind") in ("flask", "charm") else f", damage {signed_pct(o['dpsPct'])}"
                label(f"In {slot_name(o)} instead (replacing {o['replacing']}): {o['verdict']}{dmg}", 9, GREY)

    def _render_banner(self, r, tab, label):
        """Coloured box at the top of Finished / Best case: what this view assumes, readable at a glance."""
        look = TAB_LOOK[tab]
        box = tk.Frame(self.body, bg=look["banner"], padx=8, pady=5)
        box.pack(fill="x", pady=(2, 6))

        def line(text, size=9, bold=False, colour=look["text"]):
            label(text, size, colour, bold, parent=box, bg=look["banner"])

        def rune_row():
            """One chip per rune tier with what it gives; click the one you have."""
            tiers = r.get("runeTiers") or []
            if len(tiers) < 2:
                return
            dmg = any(abs(t["dpsPct"]) >= 0.05 for t in tiers)
            line("Which rune do you have? Click it (" + ("damage" if dmg else "toughness") + " with each):",
                 colour=look["text"])
            row = tk.Frame(box, bg=look["banner"])
            row.pack(anchor="w", pady=(2, 0))
            for t in tiers:
                name = RUNE_TIER_NAMES.get(t["tier"]) or ("Soul core" if "Soul Core" in t["name"] else "Special")
                chip = popup_button(row, f"{name} {pct_or_none(t['dpsPct'] if dmg else t['ehpPct'])}",
                                    lambda k=t["tier"]: self.set_rune_tier(k), padx=6, pady=1)
                if t["chosen"]:
                    chip.configure(bg=look["tab"], fg="#ffffff", font=("Segoe UI", 9, "bold"))
                chip.pack(side="left", padx=(0, 4))

        if tab == "finished":
            line("FINISHED: the item after cheap, certain upgrades", 10, True)
            if r is None or not r.get("ok"):
                return
            if r.get("nothingToDo"):
                line(r["nothingToDo"], colour=FG)
            for c in r.get("changes", []):
                line("+ " + c, colour=FG)
            rune_row()
        else:
            line("BEST CASE: Finished, plus the best mods it could still roll", 10, True)
            if r is None or not r.get("ok"):
                return
            if r.get("added"):
                for a in r["added"]:
                    line(f"+ {a['text']}   (new {a['type'].lower()})", 10, colour=FG)
            else:
                line("Same as Finished. " + (r.get("nothingToDo") or ""), colour=FG)
            rune = next((c for c in r.get("changes", []) if " socket" in c and ":" in c), None)
            if rune:
                line("Rune: " + rune.split(" in ")[0] + "  (pick yours on the Finished tab)", colour=GREY)

    @staticmethod
    def _render_best_notes(r, label):
        """How many possible mods would help, and that Best case is a ceiling, not a promise."""
        open_ = r.get("open")
        if not open_:
            return
        sides = [f"{n} {side.lower()}{'' if n == 1 else 'es'}" for side, n in
                 (("Prefix", open_["Prefix"]), ("Suffix", open_["Suffix"]))]
        how = " (worked out from the mod text)" if r.get("estimated") else ""
        label(f"Open mod slots: {sides[0]}, {sides[1]}{how}", 9, GREY, pady=(4, 0))
        for side in ("Prefix", "Suffix"):
            if open_[side] > 0 and r["possible"][side] > 0:
                label(f"{r['useful'][side]} of {r['possible'][side]} {side.lower()}es it can still roll "
                      f"would help you", 9, GREY)
        label("The ceiling: every new mod at its best roll. Real Exalts are random, and high tiers are rare.",
              8, GREY, pady=(2, 0))
