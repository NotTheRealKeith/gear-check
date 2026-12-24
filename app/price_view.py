"""The Price window: what you could sell the copied item for (pricing.py does the work).

Shows "start here" and "quick sale" prices (divines, or exalts for cheap items), how confident that is, the
3-5 closest comparable listings (price, how long ago they were listed, their key mods), and what was searched
for, including anything that had to be loosened. You price and list the item yourself; Gear Check never lists
anything.

Opened by "Show details" in the popup's MARKET block, SELL mode (main_window.market_show_all), with the
answer the block already has. Talks to: main_window.py.
"""
import tkinter as tk
import webbrowser

from app.colours import BG, BG2, FG, GREEN, RED, YELLOW, GREY, FAINT, DIVIDER
from app.pricing import fmt_age, fmt_price

CONFIDENCE_COLOURS = {"High": GREEN, "Medium": YELLOW, "Low": RED}
SHOWN = 5   # closest comparable listings shown


class PriceWindow:
    def __init__(self, app):
        self.app = app
        self.win = None
        self.url = ""

    def _ensure(self):
        if self.win is not None and self.win.winfo_exists():
            return
        w = tk.Toplevel(self.app.root)
        self.win = w
        w.title("Gear Check: Market price")
        w.configure(bg=BG)
        w.attributes("-topmost", True)
        w.protocol("WM_DELETE_WINDOW", self.close)
        f = tk.Frame(w, bg=BG, padx=14, pady=10)
        f.pack(fill="both", expand=True)
        self.title = tk.Label(f, text="", font=("Segoe UI", 12, "bold"), bg=BG, fg=FG, anchor="w")
        self.title.pack(anchor="w")
        self.status = tk.Label(f, text="", font=("Segoe UI", 10), bg=BG, fg=GREY, justify="left", wraplength=620,
                               anchor="w")
        self.status.pack(anchor="w", pady=(4, 4))
        self.body = tk.Frame(f, bg=BG)
        self.body.pack(anchor="w", fill="x")
        buttons = tk.Frame(f, bg=BG)
        buttons.pack(side="bottom", anchor="w", pady=(10, 0))
        for text, cmd in (("Open on trade site", self.open_site), ("Close", self.close)):
            b = tk.Label(buttons, text=text, bg=BG2, fg=FG, padx=10, pady=3, cursor="hand2", font=("Segoe UI", 9))
            b.bind("<Button-1>", lambda e, c=cmd: c())
            b.pack(side="left", padx=(0, 6))

    def close(self):
        if self.win is not None:
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            self.win = None

    def start(self, item_name):
        self._ensure()
        self.url = ""
        self.title.config(text=f"Market price: {item_name}")
        for c in self.body.winfo_children():
            c.destroy()
        self.set_status("Getting the trade site's lists…")
        self.win.deiconify()
        self.win.lift()

    def set_status(self, text, colour=GREY):
        if self.win is not None:
            self.status.config(text=text, fg=colour)

    def show_error(self, text):
        self._ensure()
        self.set_status(text, RED)

    def show_cached(self, item_name, r):
        """"Show details" in the popup's Market block (SELL): the full price breakdown, no new search."""
        self.start(item_name)
        self.show_result(r)

    def show_result(self, r):
        self._ensure()
        self.url = r.get("url", "")
        for c in self.body.winfo_children():
            c.destroy()
        price, rates = r["price"], r["rates"]
        self.set_status("")
        if not price:
            self.set_status("No comparable listings for instant buyout: it's probably rare or very cheap. "
                            "Gear Check won't guess a price.", YELLOW)
            self._searched(r)
            return

        top = tk.Frame(self.body, bg=BG)
        top.pack(anchor="w", pady=(0, 6))
        self._big(top, "START HERE", fmt_price(price["start"], rates), GREEN)
        self._big(top, "QUICK SALE", fmt_price(price["quick"], rates), FG)
        self._big(top, "CONFIDENCE", price["confidence"], CONFIDENCE_COLOURS[price["confidence"]])
        why = price["why"][0].upper() + price["why"][1:] + "."
        if r["kind"] == "stackable":
            why = "Price per item on the currency exchange. " + why
            if r.get("stack", 0) > 1:
                why += f" You have {r['stack']}: about {fmt_price(price['start'] * r['stack'], rates)} for all of them."
        tk.Label(self.body, text=why, font=("Segoe UI", 9), bg=BG, fg=GREY, justify="left", wraplength=620,
                 anchor="w").pack(anchor="w")

        tk.Label(self.body, text="Closest comparable listings (cheapest believable first)", font=("Segoe UI", 9, "bold"),
                 bg=BG, fg=FG, anchor="w").pack(anchor="w", pady=(10, 2))
        t = tk.Frame(self.body, bg=BG)
        t.pack(anchor="w")
        heads = ("Price", "Listed", "Stock" if r["kind"] == "stackable" else "Key mods")
        for col, h in enumerate(heads):
            tk.Label(t, text=h, font=("Segoe UI", 9, "bold"), bg=BG, fg=GREY, padx=6, anchor="w").grid(row=0, column=col, sticky="w")
        tk.Frame(t, bg=DIVIDER, height=1).grid(row=1, column=0, columnspan=3, sticky="ew", pady=2)
        for i, p in enumerate(price["used"][:SHOWN], start=2):
            third = str(p.get("stock", "")) if r["kind"] == "stackable" else ("; ".join(p.get("keys") or []) or p.get("name", ""))
            for col, (text, colour) in enumerate(((fmt_price(p["divines"], rates), FG), (fmt_age(p.get("age")), GREY),
                                                  (third, FG))):
                tk.Label(t, text=text, font=("Segoe UI", 9), bg=BG, fg=colour, padx=6, anchor="w", justify="left",
                         wraplength=420 if col == 2 else 0).grid(row=i, column=col, sticky="nw")
        self._searched(r)

    def _big(self, parent, caption, value, colour):
        box = tk.Frame(parent, bg=BG2, padx=12, pady=6)
        box.pack(side="left", padx=(0, 8))
        tk.Label(box, text=caption, font=("Segoe UI", 8, "bold"), bg=BG2, fg=GREY).pack(anchor="w")
        tk.Label(box, text=value, font=("Segoe UI", 15, "bold"), bg=BG2, fg=colour).pack(anchor="w")

    def _searched(self, r):
        notes = r["notes"]
        parts = [k["desc"] for k in notes["keys"]] + notes["other"]
        text = "Searched for: " + (", ".join(parts) if parts else "the same kind of item")
        if r["kind"] != "stackable":
            text += ". Instant buyout only."
        tk.Label(self.body, text=text, font=("Segoe UI", 9), bg=BG, fg=GREY, justify="left", wraplength=620,
                 anchor="w").pack(anchor="w", pady=(10, 0))
        if r.get("relaxed_how"):
            tk.Label(self.body, text=f"Too few were found at first, so Gear Check {r['relaxed_how']}.",
                     font=("Segoe UI", 9), bg=BG, fg=YELLOW, justify="left", wraplength=620,
                     anchor="w").pack(anchor="w")
        tk.Label(self.body, text="Prices are what sellers ask, not what items sold for. Recently listed items count "
                                 "more; ones listed days ago are probably overpriced.", font=("Segoe UI", 8), bg=BG,
                 fg=FAINT, justify="left", wraplength=620, anchor="w").pack(anchor="w", pady=(6, 0))

    def open_site(self):
        if self.url:
            webbrowser.open(self.url)
