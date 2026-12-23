"""Turning a copied item into a trade site search (the Market list's "similar items").

read_item(text)     the copied item (plain Ctrl+C, Advanced Ctrl+Alt+C, or the Market's "Copy item")
                    -> class, rarity, name, base, defences, weapon damage, and its mod lines
StatIndex(stats)    the trade site's mod list, to look up the stat id for a mod line
build_query(...)    the search: same category, instant buyout only, cheapest first, and the mods
                    that matter for your build (market.py weighs them with PoB2) at ~80% of their roll

How mods become filters:
  - Life, resistances and attributes are combined into the trade site's "pseudo" totals
    (+73 life on one mod and +16 on another = "total life at least 71").
  - Weapons: physical/elemental damage and attack speed become pDPS / eDPS filters instead.
    Armour: armour/evasion/energy shield become defence filters instead. Both on the item's own
    numbers, so local mods ("(Local)" on the trade site) don't need matching one by one.
  - Uniques are searched by name only.
  - Mods the trade site doesn't know are skipped (market.py says how many).

Used by: app/market.py. Uses nothing else in Gear Check.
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


def mod_filters(item, index, weights=None, min_pct=80, max_mods=4):
    """The stat filters for the search, and the lines that couldn't be matched.

    weights: {mod line: how much it matters for your build} from market.py (PoB2). Lines worth nothing
    for your build are left out; without weights every explicit mod counts the same.
    Returns (filters, the filters in words, unknown lines).
    """
    category = CATEGORIES.get(item["class"], "")
    is_weapon, is_armour = category.startswith("weapon"), category.startswith("armour")
    pseudo, plain, unknown = {}, {}, []
    for m in item["mods"]:
        if m["kind"] != "explicit":
            continue   # implicits come with the base, runes can be swapped
        line, text = m["line"], stat_text(m["line"])
        value = line_value(line)
        weight = (weights or {}).get(line, 1.0)
        if value is None or weight <= 0:
            continue
        if is_weapon and WEAPON_DAMAGE_LINE.match(text):
            continue
        if is_armour and DEFENCE_LINE.match(text):
            continue
        key = pseudo_key(text)
        if key:
            old = pseudo.get(key, (0, 0, []))
            pseudo[key] = (old[0] + value, old[1] + weight, old[2] + [line])
            continue
        stat_id = index.find(line, "explicit", local=is_weapon or is_armour)
        if not stat_id:
            unknown.append(line)
            continue
        old = plain.get(stat_id, (0, 0, []))
        plain[stat_id] = (old[0] + value, old[1] + weight, old[2] + [line])
    picked = sorted(list(pseudo.items()) + list(plain.items()), key=lambda kv: -kv[1][1])[:max_mods]
    filters, used = [], []
    for stat_id, (value, _, lines) in picked:
        low = roll_min(value, min_pct)
        filters.append({"id": stat_id, "value": {"min": low}})
        used.append(describe(stat_id, stat_text(lines[0]), low))
    return filters, used, unknown


def describe(stat_id, text, low):
    """A filter in words: 'total life 136+', '2+ to Level of all Melee Skills'."""
    if stat_id.startswith("pseudo."):
        what = stat_id.split("pseudo_total_", 1)[1].replace("_", " ")
        return f"total {what} {low}{'%' if 'resistance' in what else ''}+"
    return with_min(text, low)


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


def build_query(item, index, weights=None, min_pct=80, max_mods=4):
    """The search for items like `item`: same category, instant buyout ("securable"), cheapest first.
    Returns (query, notes) where notes says what was searched for, in words, for the window."""
    category = CATEGORIES.get(item["class"])
    type_filters = {}
    if category:
        type_filters["category"] = {"option": category}
    query = {"status": {"option": "securable"}, "stats": [{"type": "and", "filters": []}], "filters": {}}
    notes = {"mods": [], "unknown": [], "other": []}
    if item["rarity"] == "Unique":
        if item["name"]:
            query["name"] = item["name"]
        if item["base"]:
            query["type"] = item["base"]
        notes["other"].append("same unique")
    else:
        type_filters["rarity"] = {"option": "nonunique"}
        filters, used, unknown = mod_filters(item, index, weights, min_pct, max_mods)
        query["stats"][0]["filters"] = filters
        notes["mods"], notes["unknown"] = used, unknown
        equip = {}
        if category and category.startswith("weapon"):
            pdps, edps = weapon_dps(item)
            if pdps >= 1:
                equip["pdps"] = {"min": int(pdps * min_pct / 100)}
                notes["other"].append(f"physical DPS {int(pdps * min_pct / 100)}+")
            if edps >= 1:
                equip["edps"] = {"min": int(edps * min_pct / 100)}
                notes["other"].append(f"elemental DPS {int(edps * min_pct / 100)}+")
        if category and category.startswith("armour"):
            for name, key in (("Armour", "ar"), ("Evasion Rating", "ev"), ("Energy Shield", "es")):
                v = item["defences"].get(name)
                if v:
                    equip[key] = {"min": int(v * min_pct / 100)}
                    notes["other"].append(f"{name.lower()} {int(v * min_pct / 100)}+")
        if equip:
            query["filters"]["equipment_filters"] = {"filters": equip}
    if type_filters:
        query["filters"]["type_filters"] = {"filters": type_filters}
    return {"query": query, "sort": {"price": "asc"}}, notes
