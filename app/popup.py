"""The result popup that appears next to the mouse after a check.

Two blocks, each with its own header bar, so it's always clear where a number comes from:
    GEAR CHECK · your build   (PoB · <main skill>): everything below down to the buttons
    MARKET · trade site       (market_panel.py, teal, below a gap): BUY or SELL, filled by main_window

What the GEAR CHECK block shows, top to bottom:
    item name, then tabs (gear only; flasks and charms get no tabs):
        As listed   the item exactly as copied                      (engine compare)
        Finished    with 20% quality, rune sockets and a rune        (engine finish)
        Best case   Finished plus the best mods it could still roll  (engine best_case)
    a coloured banner saying what Finished / Best case assume, with the rune chips
    the verdict (STRONGER / WEAKER ...)
    the price, for Market listings (their "Note: ~b/o 3 exalted" line): what it buys you, and per orb
    two big tiles: DAMAGE and TOUGHNESS, green when clearly better, red when clearly worse,
        with the % and the actual amount; then the other weapon sets' skills
    the resistance box (gear only): per resistance, the change big in green / red, now → after, and a bar
        filling up to the cap (grey = kept, green = gained, red = lost); a total "toward the cap";
        a sentence only when something happens (reaches the cap, falls off it, drops); then warnings
    "Biggest hit you survive": one row with the change per damage type (PoB2's "Max Hit" lines)
    the stat changes split into BETTER and WORSE columns (repeats left out; "+ N more" opens the rest),
    other slots it could go in,
    and the "I equipped it" / "Close" buttons
The popup stays open while the Market block is still waiting for the trade site.

Finished and Best case take about a second, so they're only worked out when you click their tab,
then kept for that check (tab_results).

The popup never takes keyboard focus from the game (game_copy.make_no_activate), closes when the
mouse moves about 260 px away or after 20 s without a click, and its buttons are labels (see
popup_button for why).

Talks to: main_window.py (GearCheckApp: engine, settings, equipped_it, mark_inventory; market_toggle,
market_show_all, market_open_site, market_retry for the MARKET block).
"""
import ctypes
import time
import tkinter as tk
import traceback

from app.colours import (GEAR_HEAD, BG, BG2, FG, GREEN, RED, YELLOW, GREY, DIVIDER, FAINT, GOOD_BG, BAD_BG, TAB_LOOK,
                         RES_COLOURS, BAR_TRACK, BAR_KEPT, verdict_colour)
from app.clipboard_watch import looks_like_item
from app.market_panel import render as render_market_block
from app.game_copy import foreground_window, restore_foreground, make_no_activate
from app.settings import log
from app.wording import (TAB_NAMES, RUNE_TIER_NAMES, slot_name, skill_label, damage_amount, tough_text,
                         pct_or_none, signed_pct, pct_colour, fmt_num, res_penalty_text, res_callout,
                         res_toward_cap, item_price, price_text, tidy_changes)

CLOSE_DISTANCE = 260   # px the mouse may move away before the popup closes
CLOSE_AFTER = 20       # seconds without a click before the popup closes
WRAP = 380             # text width in px
TILE_WRAP = 170        # text width inside a Damage / Toughness tile and a Better / Worse column

# When a change counts as clearly better or worse (the same lines the verdict uses, see helpers.lua).
DAMAGE_STEP = 1        # % damage
TOUGH_STEP = 3         # % toughness
RES_STEP = 5           # % elemental resistance toward the cap, for the price sentence

# PoB2 stat lines that repeat what the Damage / Toughness tiles or the resistance row show;
# left out of Better / Worse.
IN_TILES = ("Combined Total Damage", "Combined DPS", "Full DPS", "Effective Hit Pool", "Resistance")


def change_look(pct, step):
    """(text colour, tile background, arrow) for a % change: green ▲ / red ▼ past `step`, else plain."""
    if pct >= step:
        return GREEN, GOOD_BG, "▲ "
    if pct <= -step:
        return RED, BAD_BG, "▼ "
    return FG, BG2, ""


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


def work_area(window):
    """The screen minus the taskbar (left, top, right, bottom), so the popup's bottom isn't hidden under it.
    Main monitor only; falls back to the whole screen."""
    try:
        r = (ctypes.c_long * 4)()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, r, 0):   # SPI_GETWORKAREA
            return tuple(r)
    except (AttributeError, OSError):
        pass
    return 0, 0, window.winfo_screenwidth(), window.winfo_screenheight()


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
        self.show_all = False       # "+ N more" was clicked: show every stat change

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
        self.show_all = False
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

        # GEAR CHECK block: what the item does for your build (PoB2). Its own header bar, so it can't be
        # confused with the MARKET block (trade site) further down.
        head = tk.Frame(f, bg=GEAR_HEAD, padx=8, pady=3)
        head.pack(fill="x", pady=(0, 6))
        tk.Label(head, text="GEAR CHECK · your build", font=("Segoe UI", 9, "bold"), bg=GEAR_HEAD,
                 fg=FG).pack(side="left")
        skill = r["results"][0].get("skill") if r.get("ok") else None
        tk.Label(head, text=f"PoB · {skill}" if skill else "PoB", font=("Segoe UI", 8), bg=GEAR_HEAD,
                 fg=GREY).pack(side="right")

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

        # MARKET block (trade site), below a gap. main_window.show_market fills it right after this, from a
        # cached answer or with "searching…" while the trade site answers; the verdict above stays as it is.
        self.market_frame = None
        self.market_loading = False
        if looks_like_item(item_text):
            self.market_frame = tk.Frame(f, bg=BG)
            self.market_frame.pack(anchor="w", fill="x", pady=(14, 0))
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

    # --- the MARKET block ---

    def render_market(self, mode, state, manual):
        """Show the Market block's mode and state (market_panel.py draws it). The popup stays open while the
        trade site is still answering."""
        if self.window is None or self.market_frame is None:
            return

        def clicked(fn):
            def run(*args):
                self.opened = time.time()   # a click in the Market block counts like a tab click
                fn(*args)
            return run

        actions = {"toggle": clicked(self.app.market_toggle), "show_all": clicked(self.app.market_show_all),
                   "open_site": clicked(self.app.market_open_site), "retry": clicked(self.app.market_retry)}
        self.market_loading = state.get("state") == "loading"
        render_market_block(self.market_frame, mode, state, manual, actions)
        self.place()

    def place(self):
        """Keep the popup's top-left where it first opened, but on screen whatever its new size."""
        p = self.window
        p.update_idletasks()
        x, y = self.pos
        left, top, right, bottom = work_area(p)
        x = min(max(left, x), right - p.winfo_reqwidth() - 8)
        y = min(max(top, y), bottom - p.winfo_reqheight() - 8)
        p.geometry(f"+{max(left, x)}+{max(top, y)}")

    def _auto_close(self, p):
        """Close CLOSE_AFTER seconds after the popup opened or a tab was last clicked."""
        if self.window is not p:
            return
        if self.market_loading:
            self.opened = time.time()   # still waiting for the trade site: don't close under the user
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

        # Verdict for the best slot, then what it does to your damage and toughness at a glance.
        best = r["results"][0]
        label(best["verdict"], 22, verdict_colour(best["verdict"]), True)
        label(f"in {slot_name(best)}  (replacing {best['replacing']})", 9, GREY, pady=(0, 6))
        price = item_price(self.checked_text)
        if price and tab == "listed":
            self._render_price(best, price)
        if best.get("kind") not in ("flask", "charm"):
            self._render_tiles(best)
            for o in best.get("otherSets", []):
                self._render_other_set(o)
            self._render_max_hits(best)
            if tab != "listed":
                # What the earlier tabs said for the same slot, to show what crafting adds.
                for earlier in ("listed", "finished") if tab == "best" else ("listed",):
                    o = same_slot(self.tab_results.get(earlier), best["slotName"])
                    if o:
                        label(f"{TAB_NAMES[earlier]} it was: damage {pct_or_none(o['dpsPct'])}, "
                              f"toughness {tough_text(o)}", 9, GREY)
        if best.get("resists"):
            self._render_resists(best, label)
        for prob in best["problems"]:
            if prob not in (best.get("resDrops") or []):   # those are in the resistance row
                label("⚠ " + prob, 10, YELLOW, pady=(2, 0))
        if best.get("note"):
            label("ⓘ " + best["note"], 9, GREY)
        if tab == "finished":
            label("Compared with your gear as it is now (which may not be finished either).", 8, GREY, pady=(2, 0))
        elif tab == "best":
            self._render_best_notes(r, label)

        # PoB2's stat changes, split into what gets better and what gets worse
        # (fewer on the crafted tabs, to keep the popup short).
        self._render_changes(best, 6 if tab == "listed" else 4, label)
        # Other slots the item fits.
        if len(r["results"]) > 1:
            tk.Frame(body, bg=DIVIDER, height=1).pack(fill="x", pady=6)
            for o in r["results"][1:3]:
                dmg = "" if o.get("kind") in ("flask", "charm") else f", damage {signed_pct(o['dpsPct'])}"
                label(f"In {slot_name(o)} instead (replacing {o['replacing']}): {o['verdict']}{dmg}", 9, GREY)

    def _render_tiles(self, best):
        """Two side-by-side tiles, DAMAGE and TOUGHNESS: a big coloured % and the actual amount,
        so you can tell at a glance whether the item is a step up."""
        row = tk.Frame(self.body, bg=BG)
        row.pack(fill="x", pady=(0, 4))
        row.columnconfigure(0, weight=1, uniform="tile")
        row.columnconfigure(1, weight=1, uniform="tile")
        tough_bits = []
        if abs(best.get("lifeDiff", 0)) >= 1:
            tough_bits.append(f"Life {best['lifeDiff']:+.0f}")
        if abs(best.get("esDiff", 0)) >= 1:
            tough_bits.append(f"Energy Shield {best['esDiff']:+.0f}")
        ehp_diff = best.get("ehp", 0) - best.get("ehpBefore", 0)
        ehp_amount = "effective hit pool" if abs(best["ehpPct"]) < 0.05 else f"{ehp_diff:+,.0f} effective hit pool"
        self._tile(row, 0, "DAMAGE", best["dpsPct"], DAMAGE_STEP, damage_amount(best), skill_label(best))
        self._tile(row, 1, "TOUGHNESS", best["ehpPct"], TOUGH_STEP, ehp_amount,
                   "   ".join(tough_bits) or "how big a hit you can take")

    @staticmethod
    def _tile(parent, column, title, pct, step, amount, caption):
        colour, bg, arrow = change_look(pct, step)
        box = tk.Frame(parent, bg=bg, padx=10, pady=6, highlightthickness=1,
                       highlightbackground=colour if bg != BG2 else DIVIDER)
        box.grid(row=0, column=column, sticky="nsew", padx=(0, 6) if column == 0 else 0)
        big = arrow + pct_or_none(pct) if abs(pct) >= 0.05 else "no change"
        for text, font, fg in ((title, ("Segoe UI", 8, "bold"), GREY),
                               (big, ("Segoe UI", 20, "bold"), colour),
                               (amount, ("Segoe UI", 10, "bold"), colour),
                               (caption, ("Segoe UI", 8), GREY)):
            tk.Label(box, text=text, font=font, bg=bg, fg=fg, justify="left",
                     wraplength=TILE_WRAP).pack(anchor="w")

    def _render_other_set(self, o):
        """One line for another weapon set's skill: 'Shrapnel Trap (set II)   ▼ -5.1%   -6.5 DPS'."""
        colour, _, arrow = change_look(o["dpsPct"], DAMAGE_STEP)
        row = tk.Frame(self.body, bg=BG)
        row.pack(anchor="w", pady=(1, 0))
        tk.Label(row, text=skill_label(o), font=("Segoe UI", 9), bg=BG, fg=GREY).pack(side="left")
        if abs(o["dpsPct"]) < 0.05:
            tk.Label(row, text=f"   no change  ({fmt_num(o['dpsBefore'])})", font=("Segoe UI", 9), bg=BG,
                     fg=GREY).pack(side="left")
            return
        tk.Label(row, text="   " + arrow + signed_pct(o["dpsPct"]), font=("Segoe UI", 10, "bold"), bg=BG,
                 fg=colour).pack(side="left")
        tk.Label(row, text="   " + damage_amount(o), font=("Segoe UI", 9), bg=BG, fg=colour).pack(side="left")

    def _render_price(self, best, price):
        """For a Market listing: the price, and in one sentence what it buys you (and costs you)."""
        amount, currency = price
        gains, losses = [], []
        if best.get("kind") not in ("flask", "charm"):
            if best["dpsPct"] >= DAMAGE_STEP:
                gains.append(f"{best['dpsPct']:+.1f}% damage")
            elif best["dpsPct"] <= -DAMAGE_STEP:
                losses.append(f"{-best['dpsPct']:.1f}% damage")
            if best["ehpPct"] >= TOUGH_STEP:
                gains.append(f"{best['ehpPct']:+.1f}% toughness")
            elif best["ehpPct"] <= -TOUGH_STEP:
                losses.append(f"{-best['ehpPct']:.1f}% toughness")
            res = res_toward_cap(best.get("resists") or [])
            if res >= RES_STEP:
                gains.append(f"+{res}% resistance")
            elif res <= -RES_STEP:
                losses.append(f"{-res}% resistance")
        elif best["verdict"].startswith("STRONGER"):
            gains.append("a better flask or charm")
        if gains and not losses:
            colour, text = GREEN, "Worth it: " + ", ".join(gains)
            first = best["dpsPct"] if best["dpsPct"] >= DAMAGE_STEP else (
                best["ehpPct"] if best["ehpPct"] >= TOUGH_STEP else None)
            if first is not None:
                text += f"  ({first / amount:+.1f}% {'damage' if first is best['dpsPct'] else 'toughness'} " \
                        f"per {currency})"
        elif gains:
            colour, text = YELLOW, "A trade: you get " + ", ".join(gains) + ", but lose " + ", ".join(losses)
        elif losses:
            colour, text = RED, "Not worth it: you'd lose " + ", ".join(losses)
        else:
            colour, text = RED, "Not worth it: nothing you'd notice gets better"
        box = tk.Frame(self.body, bg=BG2, padx=10, pady=5, highlightthickness=1, highlightbackground=colour)
        box.pack(fill="x", pady=(0, 6))
        top = tk.Frame(box, bg=BG2)
        top.pack(fill="x")
        tk.Label(top, text="PRICE", font=("Segoe UI", 8, "bold"), bg=BG2, fg=GREY).pack(side="left")
        tk.Label(top, text=price_text(price), font=("Segoe UI", 12, "bold"), bg=BG2, fg="#ffd27a").pack(
            side="left", padx=(8, 0))
        tk.Label(box, text=text, font=("Segoe UI", 9, "bold"), bg=BG2, fg=colour, justify="left",
                 wraplength=WRAP - 20).pack(anchor="w")

    def _render_resists(self, best, label):
        """RESISTANCES: per resistance, the change big (green up / red down), now → after small, and a bar
        that fills up to the cap: grey = what you keep, green = what you gain, red = what you lose.
        Then the total toward the cap, and a sentence only when something happens."""
        resists = best["resists"]
        box = tk.Frame(self.body, bg=BG2, padx=8, pady=5)
        box.pack(fill="x", pady=(6, 2))
        head = tk.Frame(box, bg=BG2)
        head.pack(fill="x")
        tk.Label(head, text="RESISTANCES", font=("Segoe UI", 8, "bold"), bg=BG2, fg=GREY).pack(side="left")
        total = res_toward_cap(resists)
        if total:
            tk.Label(head, text=f"{'▲' if total > 0 else '▼'} {total:+d}% toward the cap", font=("Segoe UI", 9, "bold"),
                     bg=BG2, fg=GREEN if total > 0 else RED).pack(side="right")
        else:
            tk.Label(head, text="no change toward the cap", font=("Segoe UI", 8), bg=BG2, fg=GREY).pack(side="right")
        cells = tk.Frame(box, bg=BG2)
        cells.pack(fill="x", pady=(3, 0))
        for i, r in enumerate(resists):
            cells.columnconfigure(i, weight=1, uniform="res")
            cell = tk.Frame(cells, bg=BG2)
            cell.grid(row=0, column=i, sticky="w", padx=(0, 6))
            now, after, cap = r["now"], r["after"], r["cap"]
            diff = after - now
            tk.Label(cell, text=r["name"], font=("Segoe UI", 8, "bold"), bg=BG2,
                     fg=RES_COLOURS.get(r["name"], GREY)).pack(anchor="w")
            if diff:
                big, colour = f"{'▲' if diff > 0 else '▼'} {diff:+d}", GREEN if diff > 0 else RED
            else:
                big, colour = "–", GREY
            tk.Label(cell, text=big, font=("Segoe UI", 13, "bold"), bg=BG2, fg=colour).pack(anchor="w")
            tk.Label(cell, text=f"{now}% → {after}%" if diff else f"{after}%", font=("Segoe UI", 8), bg=BG2,
                     fg=FG).pack(anchor="w")
            self._res_bar(cell, now, after, cap)
            if after >= cap:
                spare = r["afterTotal"] - cap
                status, status_colour = "capped" + (f", {spare} spare" if spare > 0 else ""), GREEN
            else:
                status, status_colour = f"{cap - after}% short", RED if after < 0 else GREY
            tk.Label(cell, text=status, font=("Segoe UI", 7), bg=BG2, fg=status_colour).pack(anchor="w")
        colours = {"good": GREEN, "bad": RED, "warn": YELLOW, "info": GREY}
        for r in resists:
            said = res_callout(r)
            if said:
                tk.Label(box, text=said[0], font=("Segoe UI", 9, "bold" if said[1] != "info" else "normal"),
                         bg=BG2, fg=colours[said[1]], justify="left", wraplength=WRAP - 20).pack(anchor="w")
        tk.Label(box, text=f"cap {resists[0]['cap']}%  ·  {res_penalty_text(best.get('resPenalty'))}",
                 font=("Segoe UI", 7), bg=BG2, fg=FAINT).pack(anchor="e", pady=(2, 0))

    @staticmethod
    def _res_bar(parent, now, after, cap, width=72, height=6):
        """A bar from 0 to the cap: grey for what you have before and after, green for the gain,
        red for the loss. Negative resistance shows as an empty bar."""
        bar = tk.Canvas(parent, width=width, height=height, bg=BAR_TRACK, highlightthickness=0)
        bar.pack(anchor="w", pady=(2, 1))

        def x(v):
            return max(0, min(v, cap)) / cap * width

        low, high = x(min(now, after)), x(max(now, after))
        if low > 0:
            bar.create_rectangle(0, 0, low, height, fill=GREEN if min(now, after) >= cap else BAR_KEPT, width=0)
        if high > low:
            bar.create_rectangle(low, 0, high, height, fill=GREEN if after > now else RED, width=0)

    def _render_max_hits(self, best):
        """One row instead of five lines: how the biggest hit you can take changes, per damage type."""
        _, max_hits = tidy_changes(best["changes"])
        if not max_hits:
            return
        row = tk.Frame(self.body, bg=BG)
        row.pack(anchor="w", pady=(3, 0))
        tk.Label(row, text="Biggest hit you survive:", font=("Segoe UI", 8), bg=BG, fg=GREY).pack(side="left")
        for kind, pct in max_hits:
            kind = {"Lightning": "Light", "Physical": "Phys"}.get(kind, kind)
            colour = GREEN if pct >= 0.5 else RED if pct <= -0.5 else GREY
            arrow = "▲" if pct >= 0.5 else "▼" if pct <= -0.5 else ""
            tk.Label(row, text=f"{kind} {arrow}{abs(pct):.0f}%", font=("Segoe UI", 8, "bold"), bg=BG,
                     fg=colour).pack(side="left", padx=(4, 0))

    def _show_all_changes(self):
        """"+ N more" was clicked: draw the tab again with every stat change."""
        if self.window is None:
            return
        self.show_all = True
        self.opened = time.time()
        r = self.tab_results.get(self.current_tab)
        if r:
            self.render_tab(r, self.current_tab)
            self.place()

    def _render_changes(self, best, limit, label):
        """PoB2's stat changes in two columns: BETTER (green) and WORSE (red)."""
        # Leave out the lines the tiles, the resistance box and the max hit row already show.
        changes, _ = tidy_changes(best["changes"])
        changes = [c for c in changes if not any(t in c["text"] for t in IN_TILES)]
        if self.show_all:
            limit = len(changes)
        # Item rarity and movement speed aren't always in PoB2's list; add them if missing.
        text = " ".join(c["text"] for c in changes)
        if abs(best.get("rarityDiff", 0)) >= 1 and "Rarity" not in text:
            changes.append({"text": f"{best['rarityDiff']:+.0f}% Item rarity", "good": best["rarityDiff"] > 0})
        if abs(best.get("moveDiff", 0)) >= 0.1 and "Movement" not in text:
            changes.append({"text": f"{best['moveDiff']:+.0f}% Movement speed", "good": best["moveDiff"] > 0})
        good = [c["text"] for c in changes if not c.get("neutral") and c.get("good")]
        bad = [c["text"] for c in changes if not c.get("neutral") and not c.get("good")]
        neutral = [c["text"] for c in changes if c.get("neutral")]
        if not (good or bad or neutral):
            return
        tk.Frame(self.body, bg=DIVIDER, height=1).pack(fill="x", pady=6)
        if good or bad:
            cols = tk.Frame(self.body, bg=BG)
            cols.pack(fill="x")
            cols.columnconfigure(0, weight=1, uniform="col")
            cols.columnconfigure(1, weight=1, uniform="col")
            for column, (title, items, colour, arrow) in enumerate((("BETTER", good, GREEN, "▲ "),
                                                                    ("WORSE", bad, RED, "▼ "))):
                col = tk.Frame(cols, bg=BG)
                col.grid(row=0, column=column, sticky="nw", padx=(0, 8) if column == 0 else 0)
                tk.Label(col, text=title, font=("Segoe UI", 8, "bold"), bg=BG, fg=colour).pack(anchor="w")
                if not items:
                    tk.Label(col, text="nothing", font=("Segoe UI", 9), bg=BG, fg=GREY).pack(anchor="w")
                for t in items[:limit]:
                    tk.Label(col, text=arrow + t, font=("Segoe UI", 9), bg=BG, fg=colour, justify="left",
                             wraplength=TILE_WRAP).pack(anchor="w")
                if len(items) > limit:
                    more = tk.Label(col, text=f"+ {len(items) - limit} more (show)", font=("Segoe UI", 8, "underline"),
                                    bg=BG, fg=GREY, cursor="hand2")
                    more.pack(anchor="w")
                    more.bind("<Button-1>", lambda e: self._show_all_changes())
        for t in neutral[:None if self.show_all else 3]:
            label("• " + t, 9, GREY)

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
