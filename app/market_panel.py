"""The MARKET block of the popup: drawing only (market_flow.py decides what it shows).

    ┌─ MARKET · trade site  [BUY]  ─────────── Trade · 10 listings · just now ─┐   teal header bar
    │ Mode:  BUY (auto)  SELL                                                    │   toggle
    │ BUY:  best value line, then a table:  # Item │ PRICE ║ FOR YOUR BUILD (PoB) │
    │ SELL: START HERE / QUICK SALE / CONFIDENCE tiles, 3 closest listings        │
    │ [Show all 10] [Open on trade site]                                          │
    └────────────────────────────────────────────────────────────────────────────┘

Every message starts with "Market:" so it can't be mistaken for Gear Check's verdict, which is drawn in its
own block above and never touched by this one. Clickable things are popup_button-style labels (see popup.py
for why not tk.Button).

Used by: popup.py. Uses: market_flow.py (source_line, short), market_view.py / pricing.py (number formats).
"""
import tkinter as tk

from app.colours import (BG, BG2, FG, GREEN, RED, YELLOW, GREY, FAINT, GOOD_BG, MARKET_ACCENT, MARKET_HEAD,
                         BUY_BADGE, SELL_BADGE, verdict_colour)
from app.market_flow import BUY, SELL, source_line, short
from app.market_view import fmt_pct, fmt_per_div, fmt_price as fmt_listing_price, pct_colour, warnings
from app.pricing import fmt_age, fmt_price

ROWS = 5         # listings shown in the popup (all of them in "Show all")
COMPARABLES = 3  # SELL: closest listings shown
CONFIDENCE_COLOURS = {"High": GREEN, "Medium": YELLOW, "Low": RED}


def chip(parent, text, command, bg=BG2, fg=FG, bold=False):
    b = tk.Label(parent, text=text, bg=bg, fg=fg, padx=8, pady=1, cursor="hand2",
                 font=("Segoe UI", 9, "bold" if bold else "normal"))
    b.bind("<Button-1>", lambda e: command())
    return b


def render(frame, mode, state, manual, actions):
    """Fill `frame` (emptied first). actions: {"toggle": f(mode), "show_all": f(), "open_site": f(),
    "retry": f()}."""
    for w in frame.winfo_children():
        w.destroy()
    frame.configure(bg=BG, highlightthickness=1, highlightbackground=MARKET_ACCENT)

    head = tk.Frame(frame, bg=MARKET_HEAD, padx=8, pady=3)
    head.pack(fill="x")
    tk.Label(head, text="MARKET · trade site", font=("Segoe UI", 9, "bold"), bg=MARKET_HEAD,
             fg=MARKET_ACCENT).pack(side="left")
    tk.Label(head, text=" BUY " if mode == BUY else " SELL ", font=("Segoe UI", 8, "bold"), fg="#ffffff",
             bg=BUY_BADGE if mode == BUY else SELL_BADGE).pack(side="left", padx=(8, 0))
    tk.Label(head, text=source_line(state), font=("Segoe UI", 8), bg=MARKET_HEAD, fg=GREY).pack(side="right")

    body = tk.Frame(frame, bg=BG, padx=8, pady=6)
    body.pack(fill="x")
    toggle = tk.Frame(body, bg=BG)
    toggle.pack(anchor="w", pady=(0, 4))
    tk.Label(toggle, text="Mode:", font=("Segoe UI", 8), bg=BG, fg=GREY).pack(side="left", padx=(0, 4))
    for m, name in ((BUY, "BUY: find it cheaper / better"), (SELL, "SELL: what it's worth")):
        on = m == mode
        label = name + ("" if not on else (" (your pick)" if manual else " (auto)"))
        chip(toggle, label, lambda m=m: actions["toggle"](m), bg=MARKET_ACCENT if on else BG2,
             fg="#ffffff" if on else GREY, bold=on).pack(side="left", padx=(0, 4))

    kind = state.get("state")
    if kind == "loading":
        line(body, "⏳ Market: " + (state.get("status") or "searching…"), GREY)
        line(body, "Gear Check's verdict above is already final; this only adds trade site prices.", FAINT, 8)
    elif kind == "error":
        line(body, "⚠ Market: " + state["message"], YELLOW)
        chip(body, "Try again", actions["retry"]).pack(anchor="w", pady=(4, 0))
    elif kind == "buy":
        _buy(body, state)
        _buttons(body, f"Show all {len(state['rows'])}" if state["rows"] else None, actions)
    elif kind == "sell":
        _sell(body, state["result"])
        _buttons(body, "Show details" if state["result"]["price"] else None, actions)


def line(parent, text, colour=FG, size=9, bold=False):
    tk.Label(parent, text=text, font=("Segoe UI", size, "bold" if bold else "normal"), bg=BG, fg=colour,
             justify="left", wraplength=420, anchor="w").pack(anchor="w")


def _buttons(body, show_text, actions):
    row = tk.Frame(body, bg=BG)
    row.pack(anchor="w", pady=(6, 0))
    if show_text:
        chip(row, show_text, actions["show_all"]).pack(side="left", padx=(0, 6))
    chip(row, "Open on trade site", actions["open_site"]).pack(side="left")


def _buy(body, state):
    rows, best = state["rows"], state["best"]
    if not rows:
        line(body, "Market: nothing like it for instant buyout right now.", YELLOW)
        return
    if best:
        line(body, f"Best value: #{best['pos']} {short(best['name'], 30)} "
                   f"({fmt_pct(best['dpsPct'])} damage for {fmt_listing_price(best)})", GREEN, bold=True)
    else:
        line(body, f"Market: {state['why']} among the cheapest {len(rows)}.", YELLOW)
    shown = rows[:ROWS]
    if best and best not in shown:
        shown = shown[:ROWS - 1] + [best]
    t = tk.Frame(body, bg=BG)
    t.pack(anchor="w", pady=(4, 0))
    # Two labelled groups that never mix: what it costs (trade site) and what it does (PoB2, your build).
    tk.Label(t, text="PRICE (trade)", font=("Segoe UI", 7, "bold"), bg=BG, fg=MARKET_ACCENT).grid(
        row=0, column=2, sticky="w", padx=4)
    tk.Label(t, text="FOR YOUR BUILD (PoB)", font=("Segoe UI", 7, "bold"), bg=BG, fg=GREY).grid(
        row=0, column=4, columnspan=4, sticky="w", padx=4)
    for col, h in enumerate(("#", "Item", "", "", "Damage", "Tough.", "Dmg%/div", "")):
        tk.Label(t, text=h, font=("Segoe UI", 8, "bold"), bg=BG, fg=GREY, padx=4).grid(row=1, column=col, sticky="w")
    for i, r in enumerate(shown, start=2):
        bg = GOOD_BG if r is best else BG
        cells = [(str(r["pos"]), FG), (short(r["name"], 22), verdict_colour(r["verdict"]) if r["ok"] else GREY),
                 (fmt_listing_price(r), FG), ("║", FAINT),
                 (fmt_pct(r.get("dpsPct")), pct_colour(r.get("dpsPct"), 1)),
                 (fmt_pct(r.get("ehpPct")), pct_colour(r.get("ehpPct"), 3)),
                 (fmt_per_div(r), FG),
                 (short(warnings(r), 22), YELLOW)]
        for col, (text, colour) in enumerate(cells):
            tk.Label(t, text=text, font=("Segoe UI", 8, "bold" if r is best else "normal"), bg=bg, fg=colour,
                     padx=4, anchor="w").grid(row=i, column=col, sticky="ew")


def _sell(body, r):
    price, rates = r["price"], r["rates"]
    if not price:
        line(body, "Market: no comparable listings for instant buyout. It's probably rare or very cheap, so "
                   "Gear Check won't guess a price.", YELLOW)
        return
    tiles = tk.Frame(body, bg=BG)
    tiles.pack(anchor="w")
    for caption, value, colour in (("START HERE", fmt_price(price["start"], rates), GREEN),
                                   ("QUICK SALE", fmt_price(price["quick"], rates), FG),
                                   ("CONFIDENCE", price["confidence"], CONFIDENCE_COLOURS[price["confidence"]])):
        box = tk.Frame(tiles, bg=BG2, padx=8, pady=3)
        box.pack(side="left", padx=(0, 6))
        tk.Label(box, text=caption, font=("Segoe UI", 7, "bold"), bg=BG2, fg=GREY).pack(anchor="w")
        tk.Label(box, text=value, font=("Segoe UI", 12, "bold"), bg=BG2, fg=colour).pack(anchor="w")
    extra = ""
    if r["kind"] == "stackable" and r.get("stack", 0) > 1:
        extra = f" · your {r['stack']}: about {fmt_price(price['start'] * r['stack'], rates)}"
    line(body, price["why"][0].upper() + price["why"][1:] + extra, GREY, 8)
    for p in price["used"][:COMPARABLES]:
        what = f"stock {p.get('stock', '?')}" if r["kind"] == "stackable" else "; ".join(p.get("keys") or []) or p.get("name", "")
        line(body, f"{fmt_price(p['divines'], rates)} · {fmt_age(p.get('age'))} · {short(what, 60)}", FG, 8)
    keys = [k["desc"] for k in r["notes"]["keys"]] + r["notes"]["other"]
    if keys:
        line(body, "Searched: " + ", ".join(keys), FAINT, 8)
    if r.get("relaxed_how"):
        line(body, f"Too few at first, so it {r['relaxed_how']}.", YELLOW, 8)
