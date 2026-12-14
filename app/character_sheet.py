"""The character sheet in the control panel: your build's numbers, laid out like PoE2's own
Character panel (press C in game) so you can compare the two at a glance.

Plain boxes and text only, never game artwork. Top to bottom, as in game:
    name, level and class                        Strength / Dexterity / Intelligence
    four big tiles: Life, Energy Shield, Mana, Spirit
    three tiles: Armour, Evasion, Block (the % chance, with the rating underneath)
    Resistances: 2 x 2, "value% (before the cap%)", green at the cap, red when negative,
        and PoB2's resistance penalty setting, since a wrong act there makes every resistance wrong
    a short list: damage of the main skill, life / energy shield / mana recovery, movement speed

Every number is PoB2's (engine GC.summary in engine/lua/gear.lua). If one doesn't match the game,
the build in PoB2 is out of date or its Configuration tab is missing something (quest rewards,
resistance penalty).

Used by: main_window.py (CharacterSheet.show after a build loads or gear changes).
"""
import tkinter as tk

from app.colours import BG, BG2, FG, GREY, GREEN, RED, DIVIDER, FAINT
from app.wording import fmt_num, res_penalty_text

WIDTH = 380

# Label colours for each stat, so the tiles read like the game's (red life, blue ES, ...).
STAT_COLOURS = {
    "Life": "#e36b6b", "Energy Shield": "#7fc4f0", "Mana": "#6f8cff", "Spirit": "#e3c46b",
    "Fire": "#ff8a4c", "Cold": "#7fd0ff", "Lightning": "#ffe066", "Chaos": "#d27fff",
}


def _pct(v):
    """'18%' / '17.2%'."""
    v = float(v or 0)
    return f"{v:.0f}%" if v == int(v) else f"{v:.1f}%"


class CharacterSheet(tk.Frame):
    """Call show(summary) with the engine's summary(); shows nothing until then."""

    def __init__(self, parent):
        super().__init__(parent, bg=BG, width=WIDTH)

    def show(self, s):
        for w in self.winfo_children():
            w.destroy()
        if not s:
            return
        self._header(s)
        self._tiles([("Life", fmt_num(s.get("life")), ""),
                     ("Energy Shield", fmt_num(s.get("es")), ""),
                     ("Mana", fmt_num(s.get("mana")), ""),
                     ("Spirit", fmt_num(s.get("spirit")),
                      f"{fmt_num(s.get('spiritReserved'))} reserved" if s.get("spiritReserved") else "")], big=True)
        block = _pct(s.get("block"))
        if s.get("spellBlock"):
            block += f" / {_pct(s.get('spellBlock'))} spells"
        self._tiles([("Armour", _pct(s.get("physReduction")), f"{fmt_num(s.get('armour'))} rating"),
                     ("Evasion", _pct(s.get("evade")), f"{fmt_num(s.get('evasion'))} rating"),
                     ("Block", block, "")], big=False)
        self._resistances(s)
        self._details(s)

    # --- pieces ---

    def _header(self, s):
        top = tk.Frame(self, bg=BG2, padx=10, pady=6)
        top.pack(fill="x")
        left = tk.Frame(top, bg=BG2)
        left.pack(side="left", anchor="n")
        tk.Label(left, text=s.get("name") or "Your build", font=("Segoe UI", 12, "bold"), bg=BG2,
                 fg=FG).pack(anchor="w")
        who = s.get("ascendancy") or s.get("class") or ""
        tk.Label(left, text=f"Level {s.get('level', '?')} {who}".strip(), font=("Segoe UI", 10), bg=BG2,
                 fg=GREY).pack(anchor="w")
        if s.get("ascendancy") and s.get("class"):
            tk.Label(left, text=s["class"], font=("Segoe UI", 8), bg=BG2, fg=FAINT).pack(anchor="w")
        right = tk.Frame(top, bg=BG2)
        right.pack(side="right", anchor="n")
        for row, (name, key) in enumerate((("Strength", "str"), ("Dexterity", "dex"), ("Intelligence", "int"))):
            tk.Label(right, text=name, font=("Segoe UI", 9), bg=BG2, fg=GREY).grid(row=row, column=0, sticky="w")
            tk.Label(right, text=fmt_num(s.get(key)), font=("Segoe UI", 9, "bold"), bg=BG2, fg=FG,
                     width=4, anchor="e").grid(row=row, column=1, sticky="e")

    def _tiles(self, tiles, big):
        """A row of equal tiles: label on top, the number big underneath, an optional small note."""
        row = tk.Frame(self, bg=BG)
        row.pack(fill="x", pady=(4, 0))
        for i, (name, value, note) in enumerate(tiles):
            row.columnconfigure(i, weight=1, uniform="tile")
            box = tk.Frame(row, bg=BG2, padx=4, pady=4, highlightthickness=1, highlightbackground=DIVIDER)
            box.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 4, 0))
            tk.Label(box, text=name.upper(), font=("Segoe UI", 7, "bold"), bg=BG2,
                     fg=STAT_COLOURS.get(name, GREY)).pack()
            tk.Label(box, text=value, font=("Segoe UI", 15 if big else 12, "bold"), bg=BG2, fg=FG).pack()
            if note:
                tk.Label(box, text=note, font=("Segoe UI", 7), bg=BG2, fg=GREY).pack()

    def _resistances(self, s):
        box = tk.Frame(self, bg=BG2, padx=10, pady=5, highlightthickness=1, highlightbackground=DIVIDER)
        box.pack(fill="x", pady=(4, 0))
        tk.Label(box, text="RESISTANCES", font=("Segoe UI", 8, "bold"), bg=BG2, fg=GREY).pack()
        grid = tk.Frame(box, bg=BG2)
        grid.pack(fill="x")
        grid.columnconfigure(0, weight=1, uniform="res")
        grid.columnconfigure(1, weight=1, uniform="res")
        for i, r in enumerate(s.get("resists") or []):
            cell = tk.Frame(grid, bg=BG2)
            cell.grid(row=i // 2, column=i % 2, sticky="ew", padx=(0, 10) if i % 2 == 0 else 0, pady=1)
            value, total, cap = r["value"], r["total"], r["cap"]
            colour = GREEN if value >= cap else RED if value < 0 else FG
            tk.Label(cell, text=r["name"], font=("Segoe UI", 10), bg=BG2,
                     fg=STAT_COLOURS.get(r["name"], FG)).pack(side="left")
            tk.Label(cell, text=f"({total}%)", font=("Segoe UI", 9), bg=BG2, fg=GREY).pack(side="right")
            tk.Label(cell, text=f"{value}%", font=("Segoe UI", 10, "bold"), bg=BG2, fg=colour).pack(side="right",
                                                                                                padx=(0, 4))
        cap = (s.get("resists") or [{}])[0].get("cap", 75)
        tk.Label(box, text=f"cap {cap}%  ·  (before the cap)  ·  {res_penalty_text(s.get('resPenalty'))}",
                 font=("Segoe UI", 7), bg=BG2, fg=FAINT).pack(pady=(2, 0))

    def _details(self, s):
        """The list under the tiles, like the sections further down the game's panel."""
        box = tk.Frame(self, bg=BG2, padx=10, pady=5, highlightthickness=1, highlightbackground=DIVIDER)
        box.pack(fill="x", pady=(4, 0))
        box.columnconfigure(1, weight=1)
        rows = []
        if s.get("skill"):
            unit = "damage per use" if s.get("perUse") else "DPS"
            rows.append((s["skill"], f"{fmt_num(s.get('dps'))} {unit}"))
            bits = [f"hit {fmt_num(s.get('hitDamage'))}"]
            if s.get("poisonDps"):
                bits.append(f"poison {fmt_num(s['poisonDps'])}/s")
            if s.get("speed"):
                bits.append(f"{s['speed']:.2f} uses/s")
            if s.get("critChance") is not None:
                bits.append(f"crit {_pct(s['critChance'])}")
            rows.append(("", ",  ".join(bits)))
        rows.append(("Life", f"{fmt_num(s.get('life'))},  regenerates {fmt_num(s.get('lifeRegen'))}/s"))
        rows.append(("Energy Shield", f"{fmt_num(s.get('es'))},  recharges {fmt_num(s.get('esRecharge'))}/s "
                                      f"after {fmt_num(s.get('esDelay'))}s"))
        rows.append(("Mana", f"{fmt_num(s.get('mana'))},  regenerates {fmt_num(s.get('manaRegen'))}/s,  "
                             f"skill costs {fmt_num(s.get('manaCost'))}"))
        rows.append(("Toughness", f"{fmt_num(s.get('ehp'))} effective hit pool"))
        if abs(s.get("moveSpeed") or 0) >= 0.5:
            rows.append(("Movement speed", f"{s['moveSpeed']:+.0f}%"))
        for i, (name, value) in enumerate(rows):
            tk.Label(box, text=name, font=("Segoe UI", 9, "bold" if name else "normal"), bg=BG2,
                     fg=STAT_COLOURS.get(name, FG)).grid(row=i, column=0, sticky="nw", padx=(0, 10))
            tk.Label(box, text=value, font=("Segoe UI", 9), bg=BG2, fg=FG if name else GREY, justify="left",
                     wraplength=WIDTH - 130).grid(row=i, column=1, sticky="w")
