"""The full BUY list: similar instant-buyout listings for the item you checked, scored on your build.

One row per listing, cheapest first (the trade site's order): price (and in divines), damage %,
toughness %, life, damage % per divine, and warnings (attributes you'd be short of, level, a resistance
falling under the cap). The best value row is highlighted (market.pick_best). Click a row for its mods
and your resistances with it. "Open on trade site" opens the same search in your browser, in the same
order, so you can buy it yourself in game. Gear Check never buys or whispers anything.

Opened by "Show all" in the popup's MARKET block, BUY mode (main_window.market_show_all), with the answer
the block already has. Talks to: main_window.py.
"""
import tkinter as tk
import webbrowser

from app.colours import BG, BG2, FG, GREEN, RED, YELLOW, GREY, FAINT, DIVIDER, GOOD_BG, verdict_colour

ATTR_SHORT = {"Str": "Str", "Dex": "Dex", "Int": "Int"}
COLUMNS = ("#", "Item", "Price", "Damage", "Toughness", "Life", "Dmg %/div", "Warnings")
CURRENCY_SHORT = {"divine": "div", "exalted": "ex", "chaos": "c", "regal": "regal", "alch": "alch",
                  "annul": "annul", "vaal": "vaal", "mirror": "mirror"}


def fmt_pct(v):
    return "–" if v is None else f"{v:+.1f}%"


def pct_colour(v, step):
    if v is None:
        return GREY
    return GREEN if v >= step else RED if v <= -step else FG


def fmt_divines(d):
    if d is None:
        return ""
    if d >= 10:
        return f"{d:.0f} div"
    if d >= 1:
        return f"{d:.1f} div"
    return f"{d:.2f} div" if d >= 0.01 else "<0.01 div"


def fmt_per_div(row):
    """Damage % per divine, blank when it doesn't apply. Big numbers (cheap items) lose the decimals."""
    v = row.get("dpsPerDiv")
    if v is None or (row.get("dpsPct") or 0) <= 0:
        return ""
    return f"{v:,.0f}" if v >= 100 else f"{v:.1f}"


def fmt_price(row):
    if row["amount"] is None:
        return "no price"
    amount = f"{row['amount']:g}"
    cur = CURRENCY_SHORT.get(row["currency"], row["currency"])
    if row["currency"] == "divine" or row["divines"] is None:
        return f"{amount} {cur}"
    return f"{amount} {cur} ({fmt_divines(row['divines'])})"


def warnings(row):
    """Short warnings for the row, e.g. 'Str 168/171', 'Level 80', 'Fire 69%'."""
    if not row["ok"]:
        return row.get("error", "")
    out = [f"{ATTR_SHORT.get(r['attr'], r['attr'])} {r['have']}/{r['need']}" for r in row["reqShort"]]
    if row["levelShort"]:
        out.append(f"needs level {row['levelShort']}")
    out += [f"{name} {after:.0f}% (cap {cap:.0f})" for name, after, cap in row["resBelow"]]
    return ", ".join(out)


class MarketWindow:
    def __init__(self, app):
        self.app = app            # GearCheckApp (its Tk root)
        self.win = None
        self.url = ""
        self.rows = []
        self.item_text = ""

    def _ensure(self):
        if self.win is not None and self.win.winfo_exists():
            return
        w = tk.Toplevel(self.app.root)
        self.win = w
        w.title("Gear Check: Market")
        w.configure(bg=BG)
        w.attributes("-topmost", True)
        w.protocol("WM_DELETE_WINDOW", self.close)
        f = tk.Frame(w, bg=BG, padx=14, pady=10)
        f.pack(fill="both", expand=True)
        self.title = tk.Label(f, text="", font=("Segoe UI", 12, "bold"), bg=BG, fg=FG, anchor="w")
        self.title.pack(anchor="w")
        self.searched = tk.Label(f, text="", font=("Segoe UI", 9), bg=BG, fg=GREY, justify="left",
                                 wraplength=760, anchor="w")
        self.searched.pack(anchor="w", pady=(2, 0))
        self.status = tk.Label(f, text="", font=("Segoe UI", 10), bg=BG, fg=GREY, justify="left",
                               wraplength=760, anchor="w")
        self.status.pack(anchor="w", pady=(6, 4))
        self.table = tk.Frame(f, bg=BG)
        self.table.pack(anchor="w", fill="x")
        self.detail = tk.Label(f, text="", font=("Consolas", 9), bg=BG2, fg=FG, justify="left", anchor="w",
                               padx=8, pady=6)
        buttons = tk.Frame(f, bg=BG)
        buttons.pack(side="bottom", anchor="w", pady=(10, 0))
        self.open_btn = self._button(buttons, "Open on trade site", self.open_site)
        self._button(buttons, "Close", self.close)
        self.footer = tk.Label(f, text="", font=("Segoe UI", 8), bg=BG, fg=FAINT, justify="left",
                               wraplength=760, anchor="w")
        self.footer.pack(side="bottom", anchor="w", pady=(8, 0))

    @staticmethod
    def _button(parent, text, command):
        b = tk.Label(parent, text=text, bg=BG2, fg=FG, padx=10, pady=3, cursor="hand2", font=("Segoe UI", 9))
        b.bind("<Button-1>", lambda e: command())
        b.pack(side="left", padx=(0, 6))
        return b

    def close(self):
        if self.win is not None:
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            self.win = None

    # ---------- states ----------

    def start(self, item_name, item_text):
        """A search has started."""
        self._ensure()
        self.item_text = item_text
        self.url, self.rows = "", []
        self.title.config(text=f"Market: {item_name}")
        self.searched.config(text="")
        self.footer.config(text="")
        self.detail.pack_forget()
        for c in self.table.winfo_children():
            c.destroy()
        self.set_status("Getting the trade site's mod list…")
        self.win.deiconify()
        self.win.lift()

    def set_status(self, text, colour=GREY):
        if self.win is not None:
            self.status.config(text=text, fg=colour)

    def show_error(self, text, item_name=None):
        self._ensure()
        if item_name:
            self.title.config(text=f"Market: {item_name}")
        self.set_status(text, RED)

    def show_cached(self, item_name, found, rows, best, why):
        """"Show all" in the popup's Market block (BUY): every listing of that search, no new search."""
        self.start(item_name, "")
        self.show_results(found, rows, best, why)

    def show_results(self, found, rows, best, why):
        self._ensure()
        self.url, self.rows = found.get("url", ""), rows
        notes = found["notes"]
        parts = [k["desc"] for k in notes["keys"]] + notes["other"]
        what = ", ".join(parts) if parts else "the same kind of item"
        text = (f"Instant buyout only, cheapest first. Searched for {what} "
                f"(at least {found['min_pct']}% of your item's rolls).")
        if notes["unknown"]:
            text += f" Skipped {len(notes['unknown'])} mod(s) the trade site doesn't know: " + "; ".join(notes["unknown"])
        self.searched.config(text=text)
        if not rows:
            self.set_status("Nothing like it for instant buyout right now. Try lowering market_min_pct in "
                            "config.ini, or check the trade site yourself.", YELLOW)
            return
        if best:
            self.set_status(f"Best value: #{best['pos']} {best['name']} ({why}).", GREEN)
        else:
            self.set_status(f"Found {found['total']}; {why} among the cheapest {len(rows)}.", YELLOW)
        self._table(rows, best)
        self.footer.config(text="Damage and toughness are changes to your build if you swapped it in, worked out "
                                "by Path of Building like the popup. Best value: most damage % per divine among "
                                "items you can wear that don't cost 3%+ toughness. The trade site has no link to a "
                                "single listing: 'Open on trade site' shows the same search in the same order, so "
                                "look for the same # there.")

    def _table(self, rows, best):
        t = self.table
        for c in t.winfo_children():
            c.destroy()
        for col, name in enumerate(COLUMNS):
            tk.Label(t, text=name, font=("Segoe UI", 9, "bold"), bg=BG, fg=GREY, anchor="w",
                     padx=6).grid(row=0, column=col, sticky="w")
        tk.Frame(t, bg=DIVIDER, height=1).grid(row=1, column=0, columnspan=len(COLUMNS), sticky="ew", pady=2)
        for i, row in enumerate(rows, start=2):
            bg = GOOD_BG if best is row else BG
            cells = [
                (str(row["pos"]), FG),
                (row["name"][:40], verdict_colour(row["verdict"]) if row["ok"] else GREY),
                (fmt_price(row), FG),
                (fmt_pct(row.get("dpsPct")), pct_colour(row.get("dpsPct"), 1)),
                (fmt_pct(row.get("ehpPct")), pct_colour(row.get("ehpPct"), 3)),
                (f"{row['lifeDiff']:+.0f}" if row["ok"] else "", pct_colour(row.get("lifeDiff"), 1)),
                (fmt_per_div(row), FG),
                (warnings(row), YELLOW),
            ]
            for col, (text, colour) in enumerate(cells):
                lab = tk.Label(t, text=text, font=("Segoe UI", 9, "bold" if best is row else "normal"), bg=bg,
                               fg=colour, anchor="w", padx=6, cursor="hand2")
                lab.grid(row=i, column=col, sticky="ew")
                lab.bind("<Button-1>", lambda e, r=row: self.show_detail(r))

    def show_detail(self, row):
        """A listing's mods and what it does to your resistances, under the table."""
        lines = [f"#{row['pos']}  {row['name']}   {fmt_price(row)}"
                 + (f"   seller: {row['seller']}" if row.get("seller") else "")]
        if row["ok"]:
            lines.append(f"{row['verdict']} in {row['slot']}")
            spare = row.get("resSpare") or {}
            if spare:
                lines.append("Resistances after: " + ", ".join(
                    f"{n} {'+' if v >= 0 else ''}{v:.0f} {'spare' if v >= 0 else 'short'}" for n, v in spare.items()))
        lines.append("")
        lines += [ln for ln in row["text"].split("\n") if ln != "--------" and not ln.startswith("Rarity:")]
        self.detail.config(text="\n".join(lines))
        self.detail.pack(anchor="w", fill="x", pady=(8, 0))

    # ---------- buttons ----------

    def open_site(self):
        if self.url:
            webbrowser.open(self.url)

