"""How numbers, slots and results are written in the window and the popup.

Everything here turns engine results (the JSON from engine/lua) into short plain-language text.
Used by: main_window.py, popup.py.
"""
from app.colours import GREEN, RED, FG

SET_NUMERALS = {1: "I", 2: "II", 3: "III"}  # weapon sets are numbered I and II in game
TAB_NAMES = {"listed": "As listed", "finished": "Finished", "best": "Best case"}
RUNE_TIER_NAMES = {"lesser": "Lesser", "normal": "Normal", "greater": "Greater", "perfect": "Perfect"}


def slot_name(result):
    """Plain-language slot name, e.g. 'main hand (weapon set II)' or 'Ring 1'."""
    ws = result.get("weaponSet")
    if not ws:
        return result["slot"]
    hand = "off hand" if result["slotName"].startswith("Weapon 2") else "main hand"
    return f"{hand} (weapon set {SET_NUMERALS.get(ws, ws)})"


def skill_label(r):
    """'Viper Strike (set I)': the skill whose damage a result measured."""
    who = r.get("skill") or "Main skill"
    ws = r.get("weaponSet") or r.get("skillSet")
    if ws:
        who += f" (set {SET_NUMERALS.get(ws, ws)})"
    return who


def damage_unit(r):
    """What the damage number counts: 'DPS', or 'damage per use' for skills like Viper Strike whose
    poison matters more than how often they hit (PoB2 shows those as Combined Total Damage)."""
    return "damage per use" if r.get("perUse") else "DPS"


def damage_amount(r):
    """'+1,455 damage per use' / '-6.5 DPS': the change in damage itself, not as a %."""
    diff = r["dps"] - r["dpsBefore"]
    if abs(r["dpsPct"]) < 0.05:
        return f"{fmt_num(r['dpsBefore'])} {damage_unit(r)}"
    return f"{'+' if diff > 0 else '-'}{fmt_num(abs(diff))} {damage_unit(r)}"


def damage_line(r):
    """'Dagger Stab (set II): +9.0%  (301 → 328 DPS)', or 'no change' if it doesn't move."""
    who, unit = skill_label(r), damage_unit(r)
    if abs(r["dpsPct"]) < 0.05:
        return f"{who}: no change  ({fmt_num(r['dpsBefore'])} {unit})"
    return f"{who}: {signed_pct(r['dpsPct'])}  ({fmt_num(r['dpsBefore'])} → {fmt_num(r['dps'])} {unit})"


def tough_text(r):
    """The toughness (effective hit pool) change of a result: '+3.4%' or 'no change'."""
    return pct_or_none(r["ehpPct"])


def pct_or_none(v):
    """'+5.6%', or 'no change' when it rounds to zero."""
    return "no change" if abs(v) < 0.05 else signed_pct(v)


def fmt_num(v):
    """A stat for the control panel: '1,234', '95.2' or '-' when unknown."""
    if v is None:
        return "-"
    v = float(v)
    if abs(v) >= 1000:
        return f"{v:,.0f}"
    return f"{v:,.1f}" if v % 1 else f"{v:,.0f}"


def signed_pct(v):
    """'+13.2%' / '-3.0%'."""
    return f"{v:+.1f}%"


def pct_colour(v, threshold):
    """Green when a % change is at least `threshold` better, red when that much worse, else normal."""
    if v >= threshold:
        return GREEN
    if v <= -threshold:
        return RED
    return FG
