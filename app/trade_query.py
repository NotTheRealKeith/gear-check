"""Reading a copied item, and the trade site's words for its mods. The pieces both Market modes share.

read_item(text)     the copied item (plain Ctrl+C, Advanced Ctrl+Alt+C, or the Market's "Copy item")
                    -> class, rarity, name, base, defences, weapon damage, item level, sockets, flags, and
                    its mod lines (with tier and roll ranges from an Advanced copy)
StatIndex(stats)    the trade site's mod list, to look up the stat id for a mod line ("(Local)" versions for
                    weapons and armour)
stat_text, line_value, pseudo_key, roll_min, with_min, weapon_dps: small helpers for the search builder

The search itself is built in trade_search.py.

Used by: trade_search.py, market.py, pricing.py, trade_listing.py. Uses nothing else in Gear Check.
"""
import re

SEPARATOR = "--------"
NUMBER = re.compile(r"[+-]?\d+(?:\.\d+)?")
RANGE = re.compile(r"(\d+(?:\.\d+)?)\(\d+(?:\.\d+)?-\d+(?:\.\d+)?\)")   # Advanced copy: 22(20-24)
RANGE_PARTS = re.compile(r"\d+(?:\.\d+)?\((\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)\)")   # the (20-24) parts
FLAG_LINES = {"Corrupted": "corrupted", "Twice Corrupted": "corrupted", "Fractured Item": "fractured",
              "Sanctified": "sanctified", "Mirrored": "mirrored"}
TAG = re.compile(r"\s*\((implicit|rune|enchant|crafted|fractured|desecrated|augmented|unmet)\)$")

# "Item Class:" in the copy -> the trade site's category.
CATEGORIES = {
    "Claws": "weapon.claw", "Daggers": "weapon.dagger", "One Hand Swords": "weapon.onesword",
    "One Hand Axes": "weapon.oneaxe", "One Hand Maces": "weapon.onemace", "Spears": "weapon.spear",
    "Flails": "weapon.flail", "Two Hand Swords": "weapon.twosword", "Two Hand Axes": "weapon.twoaxe",
    "Two Hand Maces": "weapon.twomace", "Quarterstaves": "weapon.warstaff", "Talismans": "weapon.talisman",
    "Bows": "weapon.bow", "Crossbows": "weapon.crossbow", "Wands": "weapon.wand", "Sceptres": "weapon.sceptre",
    "Staves": "weapon.staff", "Traps": "weapon.trap",
    "Helmets": "armour.helmet", "Body Armours": "armour.chest", "Gloves": "armour.gloves",
    "Boots": "armour.boots", "Quivers": "armour.quiver", "Shields": "armour.shield",
    "Foci": "armour.focus", "Bucklers": "armour.buckler",
    "Amulets": "accessory.amulet", "Belts": "accessory.belt", "Rings": "accessory.ring",
    "Jewels": "jewel", "Life Flasks": "flask.life", "Mana Flasks": "flask.mana", "Charms": "flask.charm",
}
ELEMENTS = ("Fire", "Cold", "Lightning", "Chaos")
ATTRIBUTES = ("Strength", "Dexterity", "Intelligence")

# Lines covered by the pDPS/eDPS filter on weapons, and by the defence filters on armour.
WEAPON_DAMAGE_LINE = re.compile(r"^(Adds # to # (Physical|Fire|Cold|Lightning) Damage"
                                r"|#% increased (Physical Damage|Attack Speed))$")
DEFENCE_LINE = re.compile(r"^(# to (Armour|Evasion Rating|maximum Energy Shield)"
                          r"|#% increased (Armour|Evasion Rating|Energy Shield)"
                          r"|#% increased (Armour and Evasion|Armour and Energy Shield|Evasion and Energy Shield)"
                          r"|#% increased Armour, Evasion and Energy Shield)$")


def stat_text(line):
    """'+22% to Cold Resistance' -> '#% to Cold Resistance' (how the trade site writes mods)."""
    return NUMBER.sub("#", line).replace("+#", "#").strip()


def line_value(line):
    """The number to search with: the roll, or the average of 'Adds 5 to 10' (as the trade site does)."""
    nums = [float(n) for n in NUMBER.findall(line)]
    if not nums:
        return None
    if len(nums) == 2 and re.search(r"\d+ to [+-]?\d+", line):
        return (nums[0] + nums[1]) / 2
    return nums[0]


def strip_markup(text):
    """The trade site writes '[Physical|Physical] Damage to [Attack|Attacks]'; keep the shown words."""
    text = re.sub(r"\[([^\]|]+)\|([^\]]+)\]", r"\2", text)
    return re.sub(r"\[([^\]]+)\]", r"\1", text)


def read_item(text):
    """The parts of a copied item the search needs. Returns None if it doesn't look like an item."""
    text = text.replace("\r\n", "\n").strip()
    if not text.startswith(("Item Class:", "Rarity:")):
        return None
    sections = [[ln.strip() for ln in s.strip().split("\n") if ln.strip()] for s in text.split(SEPARATOR)]
    head = sections[0]
    item = {"class": "", "rarity": "", "name": "", "base": "", "mods": [], "defences": {},
            "phys": None, "ele": [], "aps": None, "quality": 0, "ilvl": 0, "sockets": 0, "gem_level": 0,
            "stack": 0, "flags": set()}   # flags: corrupted / fractured / sanctified / mirrored
    names = []
    for ln in head:
        if ln.startswith("Item Class:"):
            item["class"] = ln.split(":", 1)[1].strip()
        elif ln.startswith("Rarity:"):
            item["rarity"] = ln.split(":", 1)[1].strip()
        else:
            names.append(ln)
    if len(names) >= 2:
        item["name"], item["base"] = names[0], names[1]
    elif names:
        item["base"] = names[0]

    item_level_seen = False
    for sec in sections[1:]:
        for ln in sec:   # flags and numbers that can sit in any section
            flag = FLAG_LINES.get(ln)
            if flag:
                item["flags"].add(flag)
            elif ln.startswith("Sockets:"):
                item["sockets"] = ln.count("S", len("Sockets:"))
            elif ln.startswith("Item Level:"):
                item["ilvl"] = int(NUMBER.findall(ln)[0])
            elif ln.startswith("Stack Size:"):
                item["stack"] = int(NUMBER.findall(ln.replace(",", ""))[0])
            elif ln.startswith("Level:") and NUMBER.search(ln):
                item["gem_level"] = int(NUMBER.findall(ln)[0])
        if any(ln.startswith("Item Level:") for ln in sec):
            item_level_seen = True
            continue
        if not item_level_seen:
            for ln in sec:   # properties: defences, weapon damage, quality
                key, _, val = ln.partition(":")
                val = TAG.sub("", val.strip())
                if key in ("Armour", "Evasion Rating", "Energy Shield") and val:
                    item["defences"][key] = float(NUMBER.findall(val)[0])
                elif key == "Physical Damage" and "-" in val:
                    lo, hi = val.split("-")[:2]
                    item["phys"] = (float(lo), float(hi))
                elif key in ("Fire Damage", "Cold Damage", "Lightning Damage", "Elemental Damage"):
                    for lo, hi in re.findall(r"(\d+)-(\d+)", val):
                        item["ele"].append((float(lo), float(hi)))
                elif key == "Attacks per Second" and val:
                    item["aps"] = float(NUMBER.findall(val)[0])
                elif key == "Quality" and val:
                    item["quality"] = float(NUMBER.findall(val)[0])
            continue
        kind_hint, tier = None, None
        for ln in sec:
            if ln.startswith("{"):   # Advanced copy header, e.g. { Prefix Modifier "Robust" (Tier: 4) … }
                kind_hint = "implicit" if "Implicit" in ln else "explicit"
                t = re.search(r"Tier: (\d+)", ln)
                tier = int(t.group(1)) if t else None
                continue
            if ln.startswith(("Note:", "Grants Skill:", "Corrupted", "Unidentified", "Sanctified", "Mirrored",
                              "Requires", "Sockets:", "Place into", "Right click", "Can be",
                              "Fractured Item", "Desecrated", "Split", "Twice Corrupted")) or ln.endswith(":"):
                continue
            tag = TAG.search(ln)
            kind = tag.group(1) if tag else (kind_hint or "explicit")
            ranges = [(float(lo), float(hi)) for lo, hi in RANGE_PARTS.findall(ln)]
            line = RANGE.sub(r"\1", TAG.sub("", ln))
            if kind == "fractured":
                item["flags"].add("fractured")
            if kind in ("crafted", "fractured", "desecrated"):
                kind = "explicit"
            if not NUMBER.search(line) and kind == "explicit" and item["rarity"] == "Unique":
                continue   # flavour text
            item["mods"].append({"line": line, "kind": kind, "raw": ln, "tier": tier, "ranges": ranges})
    return item


def weapon_dps(item):
    """(physical DPS, elemental DPS) from the copied numbers, or (0, 0)."""
    aps = item.get("aps") or 0
    pdps = sum(item["phys"]) / 2 * aps if item.get("phys") else 0
    edps = sum((lo + hi) / 2 for lo, hi in item.get("ele", [])) * aps
    return pdps, edps


class StatIndex:
    """Mod text -> trade stat id, from TradeClient.stats()."""

    def __init__(self, stats):
        self.by_kind = {}
        for group in stats.get("result", []):
            for e in group.get("entries", []):
                kind = e["id"].split(".", 1)[0]
                self.by_kind.setdefault(kind, {}).setdefault(e["text"].strip(), e["id"])

    def find(self, line, kind="explicit", local=False):
        text = stat_text(line)
        table = self.by_kind.get(kind, {})
        if local and text + " (Local)" in table:
            return table[text + " (Local)"]
        return table.get(text)


def with_min(text, low):
    """'#% to Cold Resistance', 31 -> '31%+ to Cold Resistance'."""
    if "#%" in text:
        return text.replace("#%", f"{low:g}%+", 1)
    return text.replace("#", f"{low:g}+", 1)


def pseudo_key(text):
    """The trade site's pseudo total for life / a resistance / an attribute, else None."""
    if text == "# to maximum Life":
        return "pseudo.pseudo_total_life"
    m = re.fullmatch(r"#% to (Fire|Cold|Lightning|Chaos) Resistance", text)
    if m:
        return f"pseudo.pseudo_total_{m.group(1).lower()}_resistance"
    if text == "#% to all Elemental Resistances":
        return "pseudo.pseudo_total_elemental_resistance"
    m = re.fullmatch(r"# to (Strength|Dexterity|Intelligence)", text)
    if m:
        return f"pseudo.pseudo_total_{m.group(1).lower()}"
    return None


def roll_min(value, min_pct):
    """min_pct of the roll. Small whole numbers (5 or less, like +4 to Level of all Melee Skills) stay exact:
    one level less is a different item. Other whole numbers stay whole, rounded to the nearest."""
    v = value * min_pct / 100
    if value == int(value):
        return int(value) if 0 < value <= 5 else int(v + 0.5)
    return round(v, 2)
