"""How numbers, slots and results are written in the window and the popup.

Everything here turns engine results (the JSON from engine/lua) into short plain-language text.
Used by: main_window.py, popup.py.
"""
from app.colours import GREEN, RED, FG

SET_NUMERALS = {1: "I", 2: "II", 3: "III"}  # weapon sets are numbered I and II in game
TAB_NAMES = {"listed": "As listed", "finished": "Finished", "best": "Best case"}
# PoB2's "Elemental Resistance penalty" setting (Configuration tab), as PoB2 names it.
RES_PENALTY_NAMES = {0: "Act 1", -10: "Act 2", -20: "Act 3", -30: "Act 4", -40: "Act 5", -50: "Act 6",
                     -60: "Endgame"}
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


def res_penalty_text(penalty):
    """'PoB2 penalty: Endgame (-60%)'. PoB2's default, when the build doesn't set it, is Endgame."""
    penalty = -60 if penalty is None else int(penalty)
    return f"PoB2 penalty: {RES_PENALTY_NAMES.get(penalty, 'custom')} ({penalty}%)"


def res_callout(r):
    """A sentence for the resistance changes worth shouting about: reaching the cap, falling off it,
    dropping, or spare over the cap changing. Returns (text, "good" / "bad" / "info"), or None
    (also for plain gains below the cap: the resistance row already shows those). Chaos isn't pushed."""
    name, now, after, cap = r["name"], r["now"], r["after"], r["cap"]
    spare_now, spare_after = r["nowTotal"] - cap, r["afterTotal"] - cap
    if name == "Chaos":
        return None
    if now < cap <= after:
        return f"✓ {name} resistance reaches the {cap}% cap", "good"
    if after < cap <= now:
        return f"⚠ {name} resistance falls off the cap ({now}% → {after}%, {cap - after}% short)", "bad"
    if after < now:
        return f"⚠ {name} resistance drops {now - after}% ({now}% → {after}%)", "bad"
    if after >= cap and spare_after != spare_now:
        if spare_after < spare_now:
            return f"{name} stays capped, spare over the cap {spare_now}% → {max(spare_after, 0)}%", "info"
        return f"{name} stays capped, spare over the cap {max(spare_now, 0)}% → {spare_after}%", "info"
    return None


def res_toward_cap(resists):
    """How much elemental resistance an item adds (or takes) below the cap, in total: what actually
    helps. Resistance over the cap doesn't count. Chaos isn't counted (it's hard to cap in PoE2)."""
    return sum(min(r["after"], r["cap"]) - min(r["now"], r["cap"]) for r in resists if r["name"] != "Chaos")


# Market prices: the Market's "Copy item" adds a line like "Note: ~b/o 3 exalted" (or "~price 1/2 divine").
CURRENCY_NAMES = {"exalted": "Exalted Orb", "exalt": "Exalted Orb", "divine": "Divine Orb", "chaos": "Chaos Orb",
                  "regal": "Regal Orb", "alch": "Orb of Alchemy", "alchemy": "Orb of Alchemy",
                  "aug": "Orb of Augmentation", "transmute": "Orb of Transmutation", "vaal": "Vaal Orb",
                  "annul": "Orb of Annulment", "chance": "Orb of Chance", "mirror": "Mirror of Kalandra",
                  "gold": "Gold"}


def item_price(text):
    """(amount, currency name) from the item's "Note: ~b/o 3 exalted" line, or None if it has no price."""
    import re
    m = re.search(r"^Note:\s*~(?:b/o|price)\s+([\d.]+)(?:/([\d.]+))?\s+(.+?)\s*$", text or "", re.M | re.I)
    if not m:
        return None
    try:
        amount = float(m.group(1)) / (float(m.group(2)) if m.group(2) else 1)
    except (ValueError, ZeroDivisionError):
        return None
    if amount <= 0:
        return None
    word = m.group(3).strip().lower()
    return amount, CURRENCY_NAMES.get(word, word.title())


def price_text(price):
    """'3 Exalted Orb' / '0.5 Divine Orb'."""
    amount, name = price
    return f"{fmt_num(amount)} {name}"


# --- tidying PoB2's stat lines for the popup's Better / Worse columns ---

# PoB2 lines the popup shows elsewhere or that only repeat another line:
#   Total Life, Energy Shield      -> the Toughness tile's "Life -2  Energy Shield -366"
#   Unreserved Spirit (two lines)  -> same as Total Spirit while nothing new is reserved
#   Total Damage per Poison        -> the same change as Poison DPS
REPEATED_LINES = {"Total Life", "Energy Shield", "Unreserved Spirit", "Total Damage per Poison"}
RENAMED_LINES = {"Total Spirit": "Spirit"}
SILLY_PCT = 200   # a % change this big means PoB2 started from almost nothing ("+4400% Spirit"): hide the %


def split_stat_line(text):
    """'-366 Energy Shield (-45.3%)' -> ('-366', 'Energy Shield', -45.3). The % is None when there's none;
    returns None for lines that don't look like that."""
    import re
    m = re.match(r"^([+-]?[\d,.]+%?)\s+(.+?)(?:\s+\(([+-]?[\d,.]+)%\))?$", text)
    if not m:
        return None
    pct = float(m.group(3).replace(",", "")) if m.group(3) else None
    return m.group(1), m.group(2), pct


def tidy_changes(changes):
    """PoB2's stat lines, without repeats and silly %s, and with the "Max Hit" lines taken out.
    Returns (changes, max_hits) where max_hits = [(damage type, % change), ...]."""
    tidy, max_hits = [], []
    for c in changes:
        parts = split_stat_line(c["text"])
        if not parts:
            tidy.append(c)
            continue
        amount, name, pct = parts
        if name.endswith(" Max Hit"):
            if pct is not None:
                max_hits.append((name[:-len(" Max Hit")], pct))
            continue
        if name in REPEATED_LINES:
            continue
        name = RENAMED_LINES.get(name, name)
        text = f"{amount} {name}" + (f" ({pct:+.1f}%)" if pct is not None and abs(pct) < SILLY_PCT else "")
        tidy.append(dict(c, text=text))
    return tidy, max_hits
